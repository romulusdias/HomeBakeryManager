import sqlite3
import tempfile
import threading
import unittest
import hashlib
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from http.server import ThreadingHTTPServer
import uuid

import server


ROOT = Path(__file__).resolve().parents[1]


class SpecRequirementTests(unittest.TestCase):
    def test_payment_modes_accept_only_specified_values(self):
        for mode in ("Cash", "UPI", "Bank Transfer"):
            self.assertEqual(server.validate_payment_mode(mode), mode)
        for mode in (None, "Card", "cash", ""):
            with self.subTest(mode=mode), self.assertRaises(server.ApiError):
                server.validate_payment_mode(mode)

    def test_expense_date_allows_today_and_past_but_rejects_future(self):
        today = server.date.today()
        self.assertEqual(server.validate_non_future_date(today.isoformat(), "Expense date"), today.isoformat())
        past = today.replace(day=1).isoformat()
        self.assertEqual(server.validate_non_future_date(past, "Expense date"), past)
        future = (today + server.timedelta(days=1)).isoformat()
        with self.assertRaisesRegex(server.ApiError, "cannot be in the future"):
            server.validate_non_future_date(future, "Expense date")

    def test_workbook_parser_skips_total_left_done_and_scales_real_rows_to_total(self):
        rows = [
            ["Mom", "Orders", "1", "Name", "Cake", "Cost", "Paid", "Balance", "Delivery Date"],
            ["Mom", "Orders", "2", "Customer One", "1", "500", "100", "400", "2026-12-20"],
            ["Mom", "Orders", "3", "Total", "1", "1000", "200", "800", ""],
            ["Mom", "Orders", "4", "Left", "1", "500", "100", "400", ""],
            ["Mom", "Orders", "5", "Done", "1", "500", "100", "400", ""],
        ]
        orders, invalid = server.parse_workbook_rows(rows, "test.numbers")
        self.assertEqual(invalid, 0)
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0]["customer"], "Customer One")
        self.assertEqual((orders[0]["order_total_cents"], orders[0]["paid_cents"], orders[0]["balance_cents"]),
                         (100000, 20000, 80000))

    def test_christmas_sheet_breakdown_sums_exactly_to_overall_totals(self):
        orders = [
            {"source_sheet": "Lynn", "order_total": 358574.00, "paid": 170000.10, "balance": 188573.90},
            {"source_sheet": "Mom", "order_total": 35625.00, "paid": 10000.00, "balance": 25625.00},
            {"source_sheet": "Outsourced", "order_total": 30460.00, "paid": 8000.00, "balance": 22460.00},
        ]
        expenses = [
            {"source_sheet": "Lynn", "amount": 100.01},
            {"source_sheet": "Mom", "amount": 50.02},
            {"source_sheet": "Outsourced", "amount": 25.03},
        ]
        breakdown, totals = server.build_christmas_sheet_summary(orders, expenses)
        for field in ("expected_total", "paid_total", "balance_total", "expenses_total"):
            breakdown_sum = sum(round(row[field] * 100) for row in breakdown.values())
            self.assertEqual(round(totals[field] * 100), breakdown_sum)
        self.assertEqual(totals["expected_total"], 424659.00)

    def test_existing_database_migrates_payment_modes_without_losing_rows(self):
        previous_database = server.DATABASE
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                test_database = Path(temp_dir) / "legacy.sqlite"
                with sqlite3.connect(test_database) as db:
                    db.executescript("""
                        CREATE TABLE payments (id TEXT PRIMARY KEY, order_id TEXT NOT NULL, received_date TEXT NOT NULL,
                          amount_cents INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                          deleted_at TEXT, deleted_token TEXT);
                        CREATE TABLE expenses (id TEXT PRIMARY KEY, module TEXT NOT NULL, expense_date TEXT NOT NULL,
                          category TEXT NOT NULL, description TEXT NOT NULL, amount_cents INTEGER NOT NULL,
                          source_sheet TEXT, created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                          deleted_at TEXT, deleted_token TEXT);
                        INSERT INTO payments VALUES ('p1','o1','2026-12-01',12500,'created','updated',NULL,NULL);
                        INSERT INTO expenses VALUES ('e1','regular','2026-12-01','Delivery','Flour run',9000,NULL,'u1','created','updated',NULL,NULL);
                    """)
                server.DATABASE = test_database
                server.initialize_database()
                with server.connect() as db:
                    payment = db.execute("SELECT amount_cents, payment_mode FROM payments WHERE id='p1'").fetchone()
                    expense = db.execute("SELECT amount_cents, payment_mode FROM expenses WHERE id='e1'").fetchone()
                    self.assertEqual((payment["amount_cents"], payment["payment_mode"]), (12500, None))
                    self.assertEqual((expense["amount_cents"], expense["payment_mode"]), (9000, None))
        finally:
            server.DATABASE = previous_database

    def test_repair_soft_deletes_summary_rows_and_reconciles_real_imports(self):
        previous_database = server.DATABASE
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                server.DATABASE = Path(temp_dir) / "repair.sqlite"
                server.initialize_database()
                with server.connect() as db:
                    timestamp = server.now_text()
                    records = [
                        ("a", 2026, "Order A", 500000, 150000, 350000, {"Cost": "5000", "Paid": "1500", "Balance": "3500"}),
                        ("b", 2026, "Order B", 1000000, 250000, 750000, {"Cost": "10000", "Paid": "2500", "Balance": "7500"}),
                        ("summary", 2001, "Total", 1500000, 400000, 1100000, {"Cost": "35625", "Paid": "0", "Balance": "35625"}),
                        ("left", 2001, "Left", 1500000, 400000, 1100000, {"Cost": "35625", "Paid": "0", "Balance": "35625"}),
                    ]
                    for record_id, year, customer, total, paid, balance, source_data in records:
                        db.execute("INSERT INTO christmas_orders (id, reporting_year, customer, items_json, order_total_cents, paid_cents, balance_cents, delivery_date, source_file, source_sheet, source_table, source_row, source_key, source_data_json, imported_at) VALUES (?, ?, ?, '[]', ?, ?, ?, NULL, 'test.numbers', 'Mom', 'Table 1', 2, ?, ?, ?)",
                                   (record_id, year, customer, total, paid, balance, record_id, json.dumps(source_data), timestamp))
                    server.repair_christmas_import_rows(db)
                    totals = db.execute("SELECT SUM(order_total_cents), SUM(paid_cents) FROM christmas_orders WHERE source_sheet='Mom' AND deleted_at IS NULL").fetchone()
                    self.assertEqual(tuple(totals), (3562500, 950000))
                    inactive_summaries = db.execute("SELECT COUNT(*) FROM christmas_orders WHERE deleted_at IS NOT NULL").fetchone()[0]
                    self.assertEqual(inactive_summaries, 2)
        finally:
            server.DATABASE = previous_database

    def test_api_saves_and_returns_payment_modes_for_payment_and_both_expense_modules(self):
        previous_database = server.DATABASE
        previous_port = server.PORT
        httpd = None
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                server.DATABASE = Path(temp_dir) / "api.sqlite"
                server.initialize_database()
                with server.connect() as db:
                    user_id = str(uuid.uuid4())
                    server.create_account(db, "manager", "manager", "temporary-test-password")
                    user_id = db.execute("SELECT id FROM users WHERE username='manager'").fetchone()[0]
                    order_id = str(uuid.uuid4())
                    timestamp = server.now_text()
                    db.execute("INSERT INTO orders (id, customer, item, due_date, quantity, order_total_cents, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               (order_id, "Test customer", "Cake", server.date.today().isoformat(), 1, 20000, "Planned", timestamp, timestamp))
                    token = "spec-test-session-token"
                    db.execute("INSERT INTO sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
                               (hashlib.sha256(token.encode()).hexdigest(), user_id, int(time.time()) + 3600, timestamp))
                    for order_date, sheet in (("2026-12-20", "Lynn"), ("2026-12-01", "Mom"), (None, "Outsourced")):
                        db.execute("INSERT INTO christmas_orders (id, reporting_year, customer, items_json, order_total_cents, paid_cents, balance_cents, delivery_date, source_file, source_sheet, source_table, source_row, source_key, source_data_json, imported_at) VALUES (?, 2026, ?, '[]', 1000, 200, 800, ?, 'orders.numbers', ?, 'Table 1', 2, ?, '{}', ?)",
                                   (str(uuid.uuid4()), sheet + " customer", order_date, sheet, str(uuid.uuid4()), timestamp))

                httpd = ThreadingHTTPServer((server.HOST, 0), server.RequestHandler)
                server.PORT = httpd.server_address[1]
                worker = threading.Thread(target=httpd.serve_forever, daemon=True)
                worker.start()
                root = f"http://127.0.0.1:{httpd.server_address[1]}"

                def request(path, method="GET", payload=None):
                    data = None if payload is None else json.dumps(payload).encode()
                    req = urllib.request.Request(root + path, data=data, method=method,
                                                 headers={"Cookie": f"home_bakery_session={token}", "Content-Type": "application/json"})
                    try:
                        with urllib.request.urlopen(req) as response:
                            return response.status, json.loads(response.read())
                    except urllib.error.HTTPError as error:
                        return error.code, json.loads(error.read())

                status, payment = request("/api/payments", "POST", {"order_id": order_id, "amount": 20,
                    "received_date": server.date.today().isoformat(), "payment_mode": "UPI"})
                self.assertEqual(status, 201)
                status, body = request("/api/orders")
                self.assertEqual(status, 200)
                self.assertEqual(body["orders"][0]["payments"][0]["payment_mode"], "UPI")
                status, _ = request("/api/payments/" + payment["id"], "PATCH", {"amount": 20,
                    "received_date": server.date.today().isoformat(), "payment_mode": "Bank Transfer"})
                self.assertEqual(status, 200)

                for module, mode, sheet in (("regular", "Cash", None), ("christmas", "Bank Transfer", "Mom")):
                    payload = {"module": module, "category": "Delivery", "description": "Test expense", "amount": 5,
                               "payment_mode": mode, "source_sheet": sheet, "expense_date": server.date.today().isoformat()}
                    status, expense = request("/api/expenses", "POST", payload)
                    self.assertEqual(status, 201)
                    status, rows = request("/api/expenses?module=" + module)
                    self.assertEqual(status, 200)
                    self.assertEqual(rows["expenses"][0]["payment_mode"], mode)
                    payload["payment_mode"] = "UPI"
                    status, _ = request("/api/expenses/" + expense["id"], "PATCH", payload)
                    self.assertEqual(status, 200)

                status, _ = request("/api/payments", "POST", {"order_id": order_id, "amount": 1,
                    "received_date": server.date.today().isoformat(), "payment_mode": "Card"})
                self.assertEqual(status, 400)
                status, christmas = request("/api/christmas-orders?year=2026")
                self.assertEqual(status, 200)
                self.assertEqual([row["delivery_date"] for row in christmas["orders"]],
                                 ["2026-12-01", "2026-12-20", None])
        finally:
            if httpd:
                httpd.shutdown()
                httpd.server_close()
            server.PORT = previous_port
            server.DATABASE = previous_database

    def test_ui_has_required_payment_modes_all_month_default_and_collapsible_rows(self):
        html = (ROOT / "index.html").read_text()
        script = (ROOT / "app.js").read_text()
        self.assertEqual(html.count('name="payment_mode" required'), 3)
        self.assertIn('id="christmas-imported-rows" open', html)
        self.assertIn("populateMonthOptions(byId('christmas-expense-month'), 'all')", script)
        self.assertIn("Overall total", script)


if __name__ == "__main__":
    unittest.main(verbosity=2)
