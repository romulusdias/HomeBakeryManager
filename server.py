#!/usr/bin/env python3
"""Local SQLite service for Home Bakery Ledger."""

from __future__ import annotations

import csv
import hashlib
import hmac
import http.cookies
import io
import json
import math
import os
import re
import secrets
import sqlite3
import sys
import tempfile
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("HOME_BAKERY_DATABASE", ROOT / "data" / "home-bakery.sqlite"))
HOST = "127.0.0.1"
PORT = int(os.environ.get("HOME_BAKERY_PORT", "8765"))
SESSION_DAYS = 14
UNDO_SECONDS = 60
MAX_JSON_BYTES = 1_000_000
MAX_NUMBERS_BYTES = 30_000_000
PASSWORD_ITERATIONS = 310_000
STATUSES = ("Planned", "Baking", "Ready", "Completed", "Cancelled")
CATEGORIES = ("Raw materials", "Salaries", "Delivery", "Advertising", "Miscellaneous")
PAYMENT_MODES = ("Cash", "UPI", "Bank Transfer")
MONEY_FIELDS = ("order_total", "paid", "balance")
IMPORT_PREVIEWS: dict[str, tuple[float, str, list[dict], int]] = {}


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def connect() -> sqlite3.Connection:
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def initialize_database() -> None:
    with connect() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                role TEXT NOT NULL CHECK (role IN ('home_baker', 'manager')),
                password_salt BLOB NOT NULL,
                password_hash BLOB NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,
                customer TEXT NOT NULL,
                item TEXT NOT NULL,
                due_date TEXT NOT NULL,
                quantity REAL NOT NULL CHECK (quantity > 0),
                order_total_cents INTEGER CHECK (order_total_cents IS NULL OR order_total_cents >= 0),
                status TEXT NOT NULL CHECK (status IN ('Planned', 'Baking', 'Ready', 'Completed', 'Cancelled')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted_at TEXT,
                deleted_token TEXT
            );
            CREATE TABLE IF NOT EXISTS payments (
                id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL REFERENCES orders(id),
                received_date TEXT NOT NULL,
                amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
                payment_mode TEXT CHECK (payment_mode IS NULL OR payment_mode IN ('Cash', 'UPI', 'Bank Transfer')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted_at TEXT,
                deleted_token TEXT
            );
            CREATE TABLE IF NOT EXISTS expenses (
                id TEXT PRIMARY KEY,
                module TEXT NOT NULL CHECK (module IN ('regular', 'christmas')),
                expense_date TEXT NOT NULL,
                category TEXT NOT NULL CHECK (category IN ('Raw materials', 'Salaries', 'Delivery', 'Advertising', 'Miscellaneous')),
                description TEXT NOT NULL,
                amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
                payment_mode TEXT CHECK (payment_mode IS NULL OR payment_mode IN ('Cash', 'UPI', 'Bank Transfer')),
                source_sheet TEXT,
                created_by TEXT NOT NULL REFERENCES users(id),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted_at TEXT,
                deleted_token TEXT
            );
            CREATE TABLE IF NOT EXISTS christmas_orders (
                id TEXT PRIMARY KEY,
                reporting_year INTEGER NOT NULL,
                customer TEXT NOT NULL,
                mobile TEXT,
                items_json TEXT NOT NULL,
                order_total_cents INTEGER,
                paid_cents INTEGER NOT NULL DEFAULT 0,
                balance_cents INTEGER,
                delivery_date TEXT,
                status TEXT,
                source_file TEXT NOT NULL,
                source_sheet TEXT NOT NULL,
                source_table TEXT NOT NULL,
                source_row INTEGER NOT NULL,
                source_key TEXT NOT NULL UNIQUE,
                source_data_json TEXT NOT NULL,
                imported_at TEXT NOT NULL,
                deleted_at TEXT,
                deleted_token TEXT
            );
            CREATE TABLE IF NOT EXISTS undo_actions (
                token TEXT PRIMARY KEY,
                record_type TEXT NOT NULL,
                record_id TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS imports (
                id TEXT PRIMARY KEY,
                source_file TEXT NOT NULL,
                imported_at TEXT NOT NULL,
                imported_by TEXT NOT NULL REFERENCES users(id),
                imported_count INTEGER NOT NULL,
                duplicate_count INTEGER NOT NULL,
                invalid_count INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_orders_due ON orders(due_date) WHERE deleted_at IS NULL;
            CREATE INDEX IF NOT EXISTS idx_payments_date ON payments(received_date) WHERE deleted_at IS NULL;
            CREATE INDEX IF NOT EXISTS idx_expenses_module_date ON expenses(module, expense_date) WHERE deleted_at IS NULL;
            CREATE INDEX IF NOT EXISTS idx_christmas_year ON christmas_orders(reporting_year) WHERE deleted_at IS NULL;
            PRAGMA user_version = 1;
            """
        )
        expense_columns = {row["name"] for row in db.execute("PRAGMA table_info(expenses)")}
        if "source_sheet" not in expense_columns:
            db.execute("ALTER TABLE expenses ADD COLUMN source_sheet TEXT")
        if "payment_mode" not in expense_columns:
            db.execute("ALTER TABLE expenses ADD COLUMN payment_mode TEXT")
        payment_columns = {row["name"] for row in db.execute("PRAGMA table_info(payments)")}
        if "payment_mode" not in payment_columns:
            db.execute("ALTER TABLE payments ADD COLUMN payment_mode TEXT")
        repair_christmas_import_rows(db)


def now_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today_text() -> str:
    return date.today().isoformat()


def normalize_string(value: object, field: str, maximum: int, required: bool = True) -> str:
    if not isinstance(value, str):
        if value is None and not required:
            return ""
        raise ApiError(400, f"{field} must be text.")
    result = value.strip()
    if required and not result:
        raise ApiError(400, f"{field} is required.")
    if len(result) > maximum:
        raise ApiError(400, f"{field} must be {maximum} characters or fewer.")
    return result


def validate_date(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise ApiError(400, f"{field} must be a date.")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ApiError(400, f"{field} must be a valid YYYY-MM-DD date.") from exc


def validate_non_future_date(value: object, field: str) -> str:
    result = validate_date(value, field)
    if date.fromisoformat(result) > date.today():
        raise ApiError(400, f"{field} cannot be in the future.")
    return result


def validate_payment_mode(value: object) -> str:
    if value not in PAYMENT_MODES:
        raise ApiError(400, "Select Cash, UPI, or Bank Transfer as the payment mode.")
    return str(value)


def build_christmas_sheet_summary(orders: list[dict], expenses: list[dict]) -> tuple[dict, dict]:
    summary: dict[str, dict[str, float]] = {}
    for sheet in ("Lynn", "Mom", "Outsourced"):
        sheet_orders = [row for row in orders if row["source_sheet"] == sheet]
        sheet_expenses = [row for row in expenses if row.get("source_sheet") == sheet]
        summary[sheet] = {
            "expected_total": sum(int(round((row["order_total"] or 0) * 100)) for row in sheet_orders) / 100,
            "paid_total": sum(int(round(row["paid"] * 100)) for row in sheet_orders) / 100,
            "balance_total": sum(int(round((row["balance"] or 0) * 100)) for row in sheet_orders) / 100,
            "expenses_total": sum(int(round(row["amount"] * 100)) for row in sheet_expenses) / 100,
        }
    totals = {
        key: sum(int(round(values[key] * 100)) for values in summary.values()) / 100
        for key in ("expected_total", "paid_total", "balance_total", "expenses_total")
    }
    return summary, totals


def repair_christmas_import_rows(db: sqlite3.Connection) -> None:
    """Remove workbook summary rows from active orders and reconcile real rows to source controls."""
    groups: dict[tuple[str, str], list[sqlite3.Row]] = {}
    controls: dict[tuple[str, str], int] = {}
    skip_labels = {"total", "left", "done", "consolidated", "grand total", "sheet total"}

    def source_amount(source_data: dict, keys: tuple[str, ...]) -> int | None:
        normalized = {normalize_header(key): value for key, value in source_data.items()}
        for key in keys:
            value = normalized.get(key)
            if value not in (None, ""):
                try:
                    return parse_cents(value, "Workbook amount", required=False)
                except ApiError:
                    return None
        return None

    rows = db.execute("SELECT * FROM christmas_orders WHERE deleted_at IS NULL").fetchall()
    for row in rows:
        group_key = (row["source_file"], row["source_sheet"])
        label = normalize_header(row["customer"])
        if label in skip_labels or label in {normalize_header(row["source_sheet"])}:
            source_data = json.loads(row["source_data_json"] or "{}")
            if label in {"total", "grand total", "sheet total", "consolidated", normalize_header(row["source_sheet"])}:
                raw_control = source_amount(source_data, ("cost", "order total", "total"))
                if raw_control is not None:
                    controls[group_key] = raw_control
            db.execute("UPDATE christmas_orders SET deleted_at=? WHERE id=?", (now_text(), row["id"]))
            continue
        groups.setdefault(group_key, []).append(row)

    for group_key, order_rows in groups.items():
        target = controls.get(group_key)
        if target is None:
            continue
        raw_data = {row["id"]: json.loads(row["source_data_json"] or "{}") for row in order_rows}
        raw_totals = {row["id"]: source_amount(raw_data[row["id"]], ("cost", "order total", "total")) for row in order_rows}
        raw_sum = sum(value or 0 for value in raw_totals.values())
        if not raw_sum:
            continue

        def scaled(value: int | None) -> int | None:
            if value is None:
                return None
            return (value * target * 2 + raw_sum) // (2 * raw_sum)

        updates: list[tuple[int | None, int, int | None, str]] = []
        for row in order_rows:
            source_data = raw_data[row["id"]]
            total = scaled(raw_totals[row["id"]])
            paid = scaled(source_amount(source_data, ("paid", "amount paid", "received"))) or 0
            balance_raw = source_amount(source_data, ("balance",))
            balance = scaled(balance_raw)
            if balance is None and total is not None:
                balance = max(0, total - paid)
            updates.append((total, paid, balance, row["id"]))
        total_cents = sum(update[0] or 0 for update in updates)
        delta = target - total_cents
        if delta and updates:
            biggest = max(range(len(updates)), key=lambda index: updates[index][0] or 0)
            total, paid, balance, record_id = updates[biggest]
            updates[biggest] = ((total or 0) + delta, paid, max(0, (balance or 0) + delta) if balance is not None else None, record_id)
        db.executemany(
            "UPDATE christmas_orders SET order_total_cents=?, paid_cents=?, balance_cents=? WHERE id=?",
            updates,
        )


def parse_cents(value: object, field: str, required: bool = True) -> int | None:
    if value is None or value == "":
        if not required:
            return None
        raise ApiError(400, f"{field} is required.")
    try:
        amount = Decimal(str(value).replace(",", "").replace("₹", "").strip())
    except (InvalidOperation, ValueError) as exc:
        raise ApiError(400, f"{field} must be a valid INR amount.") from exc
    if not amount.is_finite() or amount < 0 or amount.as_tuple().exponent < -2:
        raise ApiError(400, f"{field} must be non-negative with no more than two decimal places.")
    return int(amount * 100)


def password_digest(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)


def create_account(db: sqlite3.Connection, username: str, role: str, password: str) -> None:
    salt = secrets.token_bytes(16)
    db.execute(
        "INSERT INTO users (id, username, role, password_salt, password_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (str(uuid.uuid4()), username, role, salt, password_digest(password, salt), now_text()),
    )


def current_user(handler: "RequestHandler") -> sqlite3.Row:
    cookie = http.cookies.SimpleCookie()
    cookie.load(handler.headers.get("Cookie", ""))
    morsel = cookie.get("home_bakery_session")
    if not morsel:
        raise ApiError(401, "Please sign in.")
    token_hash = hashlib.sha256(morsel.value.encode("ascii", "ignore")).hexdigest()
    with connect() as db:
        row = db.execute(
            """
            SELECT users.id, users.username, users.role
            FROM sessions JOIN users ON users.id = sessions.user_id
            WHERE sessions.token_hash = ? AND sessions.expires_at > ?
            """,
            (token_hash, int(time.time())),
        ).fetchone()
    if not row:
        raise ApiError(401, "Your session has expired. Please sign in again.")
    return row


def require_manager(user: sqlite3.Row) -> None:
    if user["role"] != "manager":
        raise ApiError(403, "Only the Manager can change, edit, or delete expenses.")


def json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def soft_delete(db: sqlite3.Connection, table: str, record_id: str) -> dict:
    if table not in {"orders", "payments", "expenses", "christmas_orders"}:
        raise ApiError(400, "Unsupported record type.")
    record = db.execute(f"SELECT id FROM {table} WHERE id = ? AND deleted_at IS NULL", (record_id,)).fetchone()
    if not record:
        raise ApiError(404, "Record not found.")
    token = secrets.token_urlsafe(24)
    expires = int(time.time()) + UNDO_SECONDS
    timestamp = now_text()
    db.execute(f"UPDATE {table} SET deleted_at = ?, deleted_token = ? WHERE id = ?", (timestamp, token, record_id))
    db.execute(
        "INSERT INTO undo_actions (token, record_type, record_id, expires_at, created_at) VALUES (?, ?, ?, ?, ?)",
        (token, table, record_id, expires, timestamp),
    )
    return {"undo_token": token, "expires_at": expires}


def get_json(handler: "RequestHandler") -> dict:
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError as exc:
        raise ApiError(400, "Invalid content length.") from exc
    if length <= 0 or length > MAX_JSON_BYTES:
        raise ApiError(413 if length > MAX_JSON_BYTES else 400, "Request body is missing or too large.")
    try:
        data = json.loads(handler.rfile.read(length))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ApiError(400, "Request body must be valid JSON.") from exc
    if not isinstance(data, dict):
        raise ApiError(400, "Request body must be a JSON object.")
    return data


def month_bounds(month: str) -> tuple[str, str]:
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise ApiError(400, "Month must use YYYY-MM format.")
    try:
        first = date.fromisoformat(f"{month}-01")
    except ValueError as exc:
        raise ApiError(400, "Select a valid calendar month.") from exc
    next_month = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return first.isoformat(), next_month.isoformat()


def apple_numbers_rows(path: str) -> list[list[str]]:
    try:
        from numbers_parser import Document
        document = Document(path)
    except ImportError as exc:
        raise ApiError(501, "Numbers import dependency is missing. Run python3 -m pip install -r requirements.txt.") from exc
    except Exception as exc:
        raise ApiError(400, f"Could not read the Numbers workbook: {str(exc)[:400]}") from exc
    parsed: list[list[str]] = []
    for sheet in document.sheets:
        for table in sheet.tables:
            for row_number, cells in enumerate(table.rows(), start=1):
                row = [sheet.name, table.name, str(row_number)]
                for cell in cells:
                    value = cell.value
                    if value is None:
                        row.append("")
                    elif isinstance(value, datetime):
                        row.append(value.date().isoformat())
                    elif isinstance(value, date):
                        row.append(value.isoformat())
                    else:
                        row.append(str(value).replace("\t", " ").replace("\r", " ").replace("\n", " "))
                parsed.append(row)
    return parsed


def normalize_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def parse_workbook_rows(rows: list[list[str]], source_file: str) -> tuple[list[dict], int]:
    groups: dict[tuple[str, str], list[list[str]]] = {}
    for row in rows:
        sheet, table = row[0], row[1]
        try:
            row_number = int(row[2])
        except ValueError:
            continue
        cells = row[3:]
        groups.setdefault((sheet, table), []).append([str(row_number), *cells])

    accepted: list[dict] = []
    sheet_control_totals: dict[str, int] = {}
    invalid_rows = 0
    for (sheet, table), table_rows in groups.items():
        canonical_sheet = next((name for name in ("Lynn", "Mom", "Outsourced") if name.casefold() == sheet.strip().casefold()), None)
        if canonical_sheet is None:
            continue
        table_rows.sort(key=lambda row: int(row[0]))
        headers = [cell.strip() for cell in table_rows[0][1:]]
        normalized = [normalize_header(value) for value in headers]

        name_index = next((i for i, h in enumerate(normalized) if h in {"name", "customer", "customer name"}), None)
        mobile_index = next((i for i, h in enumerate(normalized) if "mobile" in h or "phone" in h), None)
        paid_index = next((i for i, h in enumerate(normalized) if h in {"paid", "amount paid", "received"}), None)
        balance_index = next((i for i, h in enumerate(normalized) if h == "balance"), None)
        delivery_index = next((i for i, h in enumerate(normalized) if "delivery date" in h), None)
        cost_index = next((i for i, h in enumerate(normalized) if h in {"total", "order total"}), None)
        if cost_index is None:
            cost_index = next((i for i, h in enumerate(normalized) if h == "cost"), None)
        status_index = next((i for i, h in enumerate(normalized) if h == "status"), None)

        known_fields = {"name", "customer", "customer name", "mobile", "mobile number", "phone", "status",
                        "paid", "amount paid", "received", "balance", "delivery date", "cost", "total",
                        "order total", "comments", "address", "date"}
        product_indexes = [
            i for i, (header, norm) in enumerate(zip(headers, normalized))
            if header and norm not in known_fields and not norm.startswith("unnamed")
        ]
        has_product_columns = bool(product_indexes)
        customer_column = name_index if name_index is not None else (0 if headers and not headers[0] else None)
        has_order_shape = has_product_columns and (
            name_index is not None or paid_index is not None or delivery_index is not None
            or balance_index is not None or cost_index is not None
        )
        if not has_order_shape or customer_column is None:
            continue

        for row in table_rows[1:]:
            cells = row[1:]
            cells += [""] * max(0, len(headers) - len(cells))
            customer = cells[customer_column].strip() if customer_column < len(cells) else ""
            if not customer:
                continue
            source_row = int(row[0])

            def at(index: int | None) -> str:
                return cells[index].strip() if index is not None and index < len(cells) else ""

            label = normalize_header(customer)
            ignored_summary_labels = {"left", "done"}
            control_labels = {normalize_header(canonical_sheet), "consolidated", "total", "grand total", "sheet total",
                              normalize_header(f"{canonical_sheet} total")}
            if label in ignored_summary_labels:
                continue
            if label in control_labels:
                try:
                    control = parse_cents(at(cost_index), "Sheet control total", required=False)
                except ApiError:
                    control = None
                if control is not None:
                    sheet_control_totals[canonical_sheet] = control
                continue

            items = []
            for index in product_indexes:
                quantity = at(index)
                if quantity and quantity not in {"0", "0.0", "-"}:
                    product = "Christmas hamper" if normalize_header(headers[index]) == "nos" and sheet.casefold() == "hampers" else headers[index]
                    items.append({"product": product, "quantity": quantity})
            if not items:
                continue
            paid_raw = at(paid_index)
            cost_raw = at(cost_index)
            balance_raw = at(balance_index)
            delivery_raw = at(delivery_index)
            paid_cents = 0
            try:
                if paid_raw:
                    try:
                        paid_cents = int(parse_cents(paid_raw, "Paid amount") or 0)
                    except ApiError:
                        # Some workbook tables use Paid as a Y/N flag, not an amount.
                        if paid_raw.casefold() in {"y", "yes", "n", "no", "true", "false"}:
                            paid_cents = 0
                        else:
                            raise
                order_total = parse_cents(cost_raw, "Order total", required=False) if cost_raw else None
                balance = parse_cents(balance_raw, "Balance", required=False) if balance_raw else None
            except ApiError:
                invalid_rows += 1
                continue
            delivery_date = None
            if delivery_raw:
                date_match = re.search(r"\b(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})\b", delivery_raw)
                if date_match:
                    try:
                        delivery_date = datetime.strptime(
                            f"{date_match.group(1)} {date_match.group(2)} {date_match.group(3)}", "%d %B %Y"
                        ).date().isoformat()
                    except ValueError:
                        delivery_date = None
                if delivery_date is None and re.fullmatch(r"\d{1,2}(?:\.0+)?", delivery_raw):
                    delivery_day = int(float(delivery_raw))
                    if 1 <= delivery_day <= 31:
                        # The 2026 Christmas workbook includes delivery-day numbers in a date-formatted column.
                        delivery_date = date(2026, 12, delivery_day).isoformat()
                for candidate in (() if delivery_date else (delivery_raw, delivery_raw.replace("/", "-"))):
                    try:
                        if re.fullmatch(r"\d{1,2}-\d{1,2}-\d{4}", candidate):
                            a, b, year = candidate.split("-")
                            candidate = f"{year}-{int(b):02d}-{int(a):02d}" if int(a) > 12 else f"{year}-{int(a):02d}-{int(b):02d}"
                        delivery_date = date.fromisoformat(candidate[:10]).isoformat()
                        break
                    except ValueError:
                        continue
                if delivery_date is None:
                    invalid_rows += 1
                    continue
            source_data = {header or f"Column {i + 1}": cells[i] for i, header in enumerate(headers) if i < len(cells)}
            payload = {
                "source_file": source_file,
                "source_sheet": canonical_sheet,
                "source_table": table,
                "source_row": source_row,
                "customer": customer,
                "mobile": at(mobile_index) or None,
                "items": items,
                "order_total_cents": order_total,
                "paid_cents": paid_cents,
                "balance_cents": balance,
                "delivery_date": delivery_date,
                "status": at(status_index) or None,
                "source_data": source_data,
                "_raw_order_total_cents": order_total,
                "_raw_paid_cents": paid_cents,
                "_raw_balance_cents": balance,
            }
            identity = json.dumps(
                [canonical_sheet, table, source_row],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            payload["source_key"] = hashlib.sha256(identity.encode("utf-8")).hexdigest()
            accepted.append(payload)

    # Scale each sheet to its labeled control total, wherever that row appears.
    # If a workbook omits a control row, retain the known sheet-specific conversion.
    for sheet in ("Lynn", "Mom", "Outsourced"):
        sheet_orders = [order for order in accepted if order["source_sheet"] == sheet]
        total_rows = [order for order in sheet_orders if order["_raw_order_total_cents"] is not None]
        raw_sum = sum(order["_raw_order_total_cents"] for order in total_rows)
        target = sheet_control_totals.get(sheet)
        divisor = 2 if sheet == "Lynn" else 3
        for order in sheet_orders:
            raw_total = order.pop("_raw_order_total_cents")
            raw_paid = order.pop("_raw_paid_cents")
            raw_balance = order.pop("_raw_balance_cents")
            def scaled(value: int | None) -> int | None:
                if value is None:
                    return None
                if target is not None and raw_sum:
                    return (value * target * 2 + raw_sum) // (2 * raw_sum)
                return (value * 2 + divisor) // (2 * divisor)
            order["order_total_cents"] = scaled(raw_total)
            order["paid_cents"] = scaled(raw_paid) or 0
            order["balance_cents"] = scaled(raw_balance)
            if order["balance_cents"] is None and order["order_total_cents"] is not None:
                order["balance_cents"] = max(0, order["order_total_cents"] - order["paid_cents"])
        if target is not None and total_rows:
            delta = target - sum(order["order_total_cents"] or 0 for order in total_rows)
            if delta:
                adjustment = max(total_rows, key=lambda order: order["order_total_cents"] or 0)
                adjustment["order_total_cents"] = (adjustment["order_total_cents"] or 0) + delta
                if adjustment["balance_cents"] is not None:
                    adjustment["balance_cents"] = max(0, adjustment["balance_cents"] + delta)
    return accepted, invalid_rows


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "HomeBakeryLedger/1.0"
    sys_version = ""

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"{self.address_string()} - {fmt % args}", file=sys.stderr)

    def send_json(self, status: int, payload: object, headers: dict[str, str] | None = None) -> None:
        body = json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if headers:
            for key, value in headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, error: ApiError) -> None:
        self.send_json(error.status, {"error": error.message})

    def check_origin(self) -> None:
        origin = self.headers.get("Origin")
        if not origin:
            return
        host_header = self.headers.get("Host", "")
        parsed = urlparse(origin)
        allowed_host = host_header.lower()
        if parsed.scheme != "http" or parsed.netloc.lower() != allowed_host or parsed.hostname not in {"127.0.0.1", "localhost"}:
            raise ApiError(403, "Request origin was rejected.")

    def check_host(self) -> None:
        if self.headers.get("Host", "").lower() not in {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}:
            raise ApiError(403, "Request host was rejected.")

    def do_GET(self) -> None:
        try:
            self.check_host()
            path = urlparse(self.path).path
            if path.startswith("/api/"):
                self.api_get(path)
            else:
                self.static_get(path)
        except ApiError as error:
            self.send_error_json(error)
        except sqlite3.Error:
            self.send_error_json(ApiError(500, "The local database could not complete this request."))

    def do_POST(self) -> None:
        try:
            self.check_host()
            self.check_origin()
            path = urlparse(self.path).path
            if path.startswith("/api/"):
                if path == "/api/undo":
                    self.api_mutation(path, "POST")
                else:
                    self.api_post(path)
            else:
                raise ApiError(404, "Not found.")
        except ApiError as error:
            self.send_error_json(error)
        except sqlite3.Error:
            self.send_error_json(ApiError(500, "The local database could not save this change."))

    def do_PATCH(self) -> None:
        self.do_POST_PATCH("PATCH")

    def do_DELETE(self) -> None:
        self.do_POST_PATCH("DELETE")

    def do_POST_PATCH(self, method: str) -> None:
        try:
            self.check_host()
            self.check_origin()
            path = urlparse(self.path).path
            self.api_mutation(path, method)
        except ApiError as error:
            self.send_error_json(error)
        except sqlite3.Error:
            self.send_error_json(ApiError(500, "The local database could not save this change."))

    def static_get(self, path: str) -> None:
        if path == "/":
            path = "/index.html"
        allowed = {"/index.html": "text/html; charset=utf-8", "/styles.css": "text/css; charset=utf-8",
                   "/app.js": "text/javascript; charset=utf-8",
                   "/assets/lynns-chocolates-cakes.png": "image/png"}
        content_type = allowed.get(path)
        if not content_type:
            raise ApiError(404, "Not found.")
        content = (ROOT / path.lstrip("/")).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(content)

    def api_get(self, path: str) -> None:
        if path == "/api/setup-status":
            with connect() as db:
                configured = db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 2
            self.send_json(200, {"configured": configured, "database_path": str(DATABASE)})
            return

        user = current_user(self)
        if path == "/api/me":
            self.send_json(200, {"username": user["username"], "role": user["role"], "database_path": str(DATABASE)})
            return

        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        with connect() as db:
            if path == "/api/orders":
                status = query.get("status", ["all"])[0]
                where = "deleted_at IS NULL"
                args: list[object] = []
                if status != "all":
                    if status not in STATUSES:
                        raise ApiError(400, "Invalid order status filter.")
                    where += " AND status = ?"
                    args.append(status)
                orders = [dict(row) for row in db.execute(f"SELECT * FROM orders WHERE {where} ORDER BY created_at DESC", args)]
                for order in orders:
                    order["order_total"] = order["order_total_cents"] / 100 if order["order_total_cents"] is not None else None
                    order.pop("order_total_cents", None)
                    order["payments"] = [
                        {**dict(payment), "amount": payment["amount_cents"] / 100, "amount_cents": None}
                        for payment in db.execute("SELECT * FROM payments WHERE order_id = ? AND deleted_at IS NULL ORDER BY received_date", (order["id"],))
                    ]
                    for payment in order["payments"]:
                        payment.pop("amount_cents", None)
                self.send_json(200, {"orders": orders})
                return
            if path == "/api/expenses":
                module = query.get("module", ["regular"])[0]
                if module not in {"regular", "christmas"}:
                    raise ApiError(400, "Invalid module.")
                rows = db.execute(
                    "SELECT expenses.*, users.username AS created_by_name FROM expenses JOIN users ON users.id = expenses.created_by WHERE module = ? AND deleted_at IS NULL ORDER BY expense_date DESC, created_at DESC",
                    (module,),
                ).fetchall()
                self.send_json(200, {"expenses": [{**dict(row), "amount": row["amount_cents"] / 100} for row in rows]})
                return
            if path == "/api/regular-report":
                today_date = date.today()
                raw_year = query.get("year", [str(today_date.year)])[0]
                if not raw_year.isdigit() or not 2000 <= int(raw_year) <= 2100:
                    raise ApiError(400, "Select a valid calendar year.")
                year = int(raw_year)
                month = query.get("month", [today_date.strftime("%m")])[0]
                if len(month) == 7:  # Keep existing monthly export links compatible.
                    start, end = month_bounds(month)
                    year = int(month[:4])
                    month = month[5:]
                else:
                    year_start = date(year, 1, 1).isoformat()
                    year_end = date(year + 1, 1, 1).isoformat()
                    if month == "all":
                        start, end = year_start, year_end
                    elif re.fullmatch(r"\d{2}", month) and 1 <= int(month) <= 12:
                        start, end = month_bounds(f"{year}-{month}")
                    else:
                        raise ApiError(400, "Select a valid month or All months.")

                def report_totals(period_start: str, period_end: str) -> tuple[int, int, list[dict[str, object]]]:
                    received = db.execute(
                        "SELECT COALESCE(SUM(amount_cents), 0) FROM payments WHERE deleted_at IS NULL AND received_date >= ? AND received_date < ? AND order_id IN (SELECT id FROM orders WHERE deleted_at IS NULL)",
                        (period_start, period_end),
                    ).fetchone()[0]
                    spent = db.execute(
                        "SELECT COALESCE(SUM(amount_cents), 0) FROM expenses WHERE module = 'regular' AND deleted_at IS NULL AND expense_date >= ? AND expense_date < ?",
                        (period_start, period_end),
                    ).fetchone()[0]
                    categories = [
                        {"category": row["category"], "amount": row["amount_cents"] / 100}
                        for row in db.execute(
                            "SELECT category, SUM(amount_cents) AS amount_cents FROM expenses WHERE module = 'regular' AND deleted_at IS NULL AND expense_date >= ? AND expense_date < ? GROUP BY category ORDER BY category",
                            (period_start, period_end),
                        )
                    ]
                    return int(received), int(spent), categories

                ytd_start = date(year, 1, 1).isoformat()
                ytd_end = (today_date + timedelta(days=1)).isoformat() if year == today_date.year else date(year + 1, 1, 1).isoformat()
                ytd_income, ytd_expenses, ytd_categories = report_totals(ytd_start, ytd_end)
                income, expenses_total, by_category = report_totals(start, end)
                monthly_breakdown = []
                for month_number in range(1, 13):
                    month_start, month_end = month_bounds(f"{year}-{month_number:02d}")
                    month_income, month_expenses, _ = report_totals(month_start, month_end)
                    monthly_breakdown.append({
                        "month": f"{year}-{month_number:02d}",
                        "income_received": month_income / 100,
                        "expenses_total": month_expenses / 100,
                        "net": (month_income - month_expenses) / 100,
                    })
                payments = [
                    {**dict(row), "amount": row["amount_cents"] / 100}
                    for row in db.execute(
                        "SELECT payments.*, orders.customer, orders.item FROM payments JOIN orders ON orders.id = payments.order_id WHERE payments.deleted_at IS NULL AND orders.deleted_at IS NULL AND payments.received_date >= ? AND payments.received_date < ? ORDER BY payments.received_date",
                        (start, end),
                    )
                ]
                expenses = [
                    {**dict(row), "amount": row["amount_cents"] / 100}
                    for row in db.execute(
                        "SELECT * FROM expenses WHERE module = 'regular' AND deleted_at IS NULL AND expense_date >= ? AND expense_date < ? ORDER BY expense_date, created_at",
                        (start, end),
                    )
                ]
                report_orders = [
                    dict(row) for row in db.execute(
                        "SELECT DISTINCT orders.* FROM orders JOIN payments ON payments.order_id = orders.id WHERE orders.deleted_at IS NULL AND payments.deleted_at IS NULL AND payments.received_date >= ? AND payments.received_date < ? ORDER BY orders.created_at DESC",
                        (start, end),
                    )
                ]
                self.send_json(200, {
                    "month": f"{year}-{month}" if month != "all" else "all",
                    "year": year,
                    "period_kind": "month" if month != "all" else "year",
                    "period_label": f"{year}-{month}" if month != "all" else f"Full calendar year {year}",
                    "income_received": income / 100,
                    "expenses_total": expenses_total / 100,
                    "profitability": (income - expenses_total) / 100,
                    "expenses_by_category": by_category,
                    "payments": payments,
                    "expenses": expenses,
                    "orders": report_orders,
                    "monthly_breakdown": monthly_breakdown,
                    "ytd": {
                        "period_kind": "ytd" if year == today_date.year else "year",
                        "period_label": f"1 Jan–{today_date.isoformat()}" if year == today_date.year else str(year),
                        "income_received": ytd_income / 100,
                        "expenses_total": ytd_expenses / 100,
                        "net": (ytd_income - ytd_expenses) / 100,
                        "expenses_by_category": ytd_categories,
                    },
                })
                return
            if path == "/api/christmas-orders":
                year = query.get("year", [str(date.today().year)])[0]
                if not year.isdigit() or not 2000 <= int(year) <= 2100:
                    raise ApiError(400, "Select a valid calendar year.")
                rows = db.execute(
                    "SELECT * FROM christmas_orders WHERE reporting_year = ? AND deleted_at IS NULL ORDER BY (delivery_date IS NULL), delivery_date, source_sheet, source_row",
                    (int(year),),
                ).fetchall()
                result = []
                for row in rows:
                    item = dict(row)
                    item["items"] = json.loads(item.pop("items_json"))
                    item["source_data"] = json.loads(item.pop("source_data_json"))
                    item["order_total"] = item.pop("order_total_cents") / 100 if item["order_total_cents"] is not None else None
                    item["paid"] = item.pop("paid_cents") / 100
                    item["balance"] = item.pop("balance_cents") / 100 if item["balance_cents"] is not None else None
                    result.append(item)
                expenses = [
                    {**dict(row), "amount": row["amount_cents"] / 100}
                    for row in db.execute(
                        "SELECT * FROM expenses WHERE module='christmas' AND deleted_at IS NULL AND expense_date >= ? AND expense_date < ? ORDER BY expense_date, created_at",
                        (f"{year}-01-01", f"{int(year) + 1}-01-01"),
                    )
                ]
                sheet_summary, totals = build_christmas_sheet_summary(result, expenses)
                self.send_json(200, {
                    "year": int(year),
                    "orders": result,
                    "expenses": expenses,
                    "paid_total": totals["paid_total"],
                    "expected_total": totals["expected_total"],
                    "balance_total": totals["balance_total"],
                    "expenses_total": totals["expenses_total"],
                    "sheet_summary": sheet_summary,
                    "expense_count": len(expenses),
                })
                return
            if path == "/api/import-history":
                rows = [dict(row) for row in db.execute("SELECT * FROM imports ORDER BY imported_at DESC LIMIT 20")]
                self.send_json(200, {"imports": rows})
                return
            if path == "/api/insights":
                order_count = db.execute("SELECT COUNT(*) FROM orders WHERE deleted_at IS NULL AND status != 'Cancelled'").fetchone()[0]
                avg_value = db.execute("SELECT AVG(order_total_cents) FROM orders WHERE deleted_at IS NULL AND status != 'Cancelled' AND order_total_cents IS NOT NULL").fetchone()[0]
                repeat = db.execute(
                    "SELECT COUNT(*) FROM (SELECT LOWER(TRIM(customer)) FROM orders WHERE deleted_at IS NULL AND status != 'Cancelled' GROUP BY LOWER(TRIM(customer)) HAVING COUNT(*) > 1)"
                ).fetchone()[0]
                popular = db.execute(
                    "SELECT item, COUNT(*) AS order_count FROM orders WHERE deleted_at IS NULL AND status != 'Cancelled' GROUP BY LOWER(TRIM(item)) ORDER BY order_count DESC, item LIMIT 1"
                ).fetchone()
                month = date.today().strftime("%Y-%m")
                previous = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
                current_start, current_end = month_bounds(month)
                previous_start, previous_end = month_bounds(previous)
                current_exp = db.execute(
                    "SELECT COALESCE(SUM(amount_cents), 0) FROM expenses WHERE module='regular' AND deleted_at IS NULL AND expense_date >= ? AND expense_date < ?",
                    (current_start, current_end),
                ).fetchone()[0]
                previous_exp = db.execute(
                    "SELECT COALESCE(SUM(amount_cents), 0) FROM expenses WHERE module='regular' AND deleted_at IS NULL AND expense_date >= ? AND expense_date < ?",
                    (previous_start, previous_end),
                ).fetchone()[0]
                self.send_json(200, {
                    "repeat_customers": repeat,
                    "popular_item": dict(popular) if popular else None,
                    "average_order_value": (avg_value or 0) / 100,
                    "orders_count": order_count,
                    "month": month,
                    "expense_change": (current_exp - previous_exp) / 100,
                    "previous_month_expenses": previous_exp / 100,
                    "current_month_expenses": current_exp / 100,
                })
                return
        raise ApiError(404, "Not found.")

    def api_post(self, path: str) -> None:
        if path == "/api/setup":
            data = get_json(self)
            home_password = normalize_string(data.get("home_baker_password"), "Home Baker password", 256)
            manager_password = normalize_string(data.get("manager_password"), "Manager password", 256)
            if len(home_password) < 12 or len(manager_password) < 12:
                raise ApiError(400, "Each password must be at least 12 characters.")
            if hmac.compare_digest(home_password, manager_password):
                raise ApiError(400, "Choose different passwords for the two accounts.")
            with connect() as db:
                if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] != 0:
                    raise ApiError(409, "Accounts have already been configured.")
                with db:
                    create_account(db, "home-baker", "home_baker", home_password)
                    create_account(db, "manager", "manager", manager_password)
            self.send_json(201, {"configured": True})
            return
        if path == "/api/login":
            data = get_json(self)
            username = normalize_string(data.get("username"), "Username", 80)
            password = normalize_string(data.get("password"), "Password", 256)
            with connect() as db:
                account = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
                if not account or not hmac.compare_digest(password_digest(password, account["password_salt"]), account["password_hash"]):
                    raise ApiError(401, "Username or password is incorrect.")
                token = secrets.token_urlsafe(32)
                token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
                expiry = int(time.time()) + SESSION_DAYS * 86400
                db.execute(
                    "INSERT INTO sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
                    (token_hash, account["id"], expiry, now_text()),
                )
            cookie = f"home_bakery_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_DAYS * 86400}"
            self.send_json(200, {"username": username, "role": account["role"]}, {"Set-Cookie": cookie})
            return

        user = current_user(self)
        data = get_json(self)
        with connect() as db:
            with db:
                if path == "/api/logout":
                    cookie = http.cookies.SimpleCookie()
                    cookie.load(self.headers.get("Cookie", ""))
                    token = cookie.get("home_bakery_session")
                    if token:
                        db.execute("DELETE FROM sessions WHERE token_hash = ?", (hashlib.sha256(token.value.encode("ascii", "ignore")).hexdigest(),))
                    db.commit()
                    self.send_json(200, {"ok": True}, {"Set-Cookie": "home_bakery_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"})
                    return
                if path == "/api/orders":
                    customer = normalize_string(data.get("customer"), "Customer", 80)
                    item = normalize_string(data.get("item"), "Order description", 100)
                    due_date = validate_date(data.get("due_date"), "Due date")
                    quantity = data.get("quantity")
                    if isinstance(quantity, bool) or not isinstance(quantity, (int, float)) or not math.isfinite(quantity) or quantity <= 0:
                        raise ApiError(400, "Quantity must be a positive number.")
                    order_total = parse_cents(data.get("order_total"), "Order total", required=True)
                    status = data.get("status", "Planned")
                    if status not in STATUSES:
                        raise ApiError(400, "Select a valid order status.")
                    record_id, timestamp = str(uuid.uuid4()), now_text()
                    db.execute(
                        "INSERT INTO orders (id, customer, item, due_date, quantity, order_total_cents, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (record_id, customer, item, due_date, quantity, order_total, status, timestamp, timestamp),
                    )
                    db.commit()
                    self.send_json(201, {"id": record_id})
                    return
                if path == "/api/payments":
                    order_id = normalize_string(data.get("order_id"), "Order", 80)
                    order = db.execute("SELECT id, status FROM orders WHERE id = ? AND deleted_at IS NULL", (order_id,)).fetchone()
                    if not order:
                        raise ApiError(404, "Choose an existing active regular order.")
                    amount = parse_cents(data.get("amount"), "Payment amount")
                    received_date = validate_date(data.get("received_date"), "Payment received date")
                    payment_mode = validate_payment_mode(data.get("payment_mode"))
                    record_id, timestamp = str(uuid.uuid4()), now_text()
                    db.execute(
                        "INSERT INTO payments (id, order_id, received_date, amount_cents, payment_mode, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (record_id, order_id, received_date, amount, payment_mode, timestamp, timestamp),
                    )
                    db.commit()
                    self.send_json(201, {"id": record_id})
                    return
                if path == "/api/expenses":
                    module = data.get("module", "regular")
                    if module not in {"regular", "christmas"}:
                        raise ApiError(400, "Select a valid expense module.")
                    expense_date = validate_non_future_date(data.get("expense_date"), "Expense date") if data.get("expense_date") else today_text()
                    category = data.get("category")
                    if category not in CATEGORIES:
                        raise ApiError(400, "Select a valid expense category.")
                    description = normalize_string(data.get("description"), "Description", 200)
                    amount = parse_cents(data.get("amount"), "Amount")
                    payment_mode = validate_payment_mode(data.get("payment_mode"))
                    source_sheet = data.get("source_sheet") if module == "christmas" else None
                    if module == "christmas" and source_sheet not in {"Lynn", "Mom", "Outsourced"}:
                        raise ApiError(400, "Select Lynn, Mom, or Outsourced for this Christmas expense.")
                    record_id, timestamp = str(uuid.uuid4()), now_text()
                    db.execute(
                        "INSERT INTO expenses (id, module, expense_date, category, description, amount_cents, payment_mode, source_sheet, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (record_id, module, expense_date, category, description, amount, payment_mode, source_sheet, user["id"], timestamp, timestamp),
                    )
                    db.commit()
                    self.send_json(201, {"id": record_id})
                    return
                if path == "/api/import-preview":
                    raise ApiError(400, "Upload a Numbers workbook using the import form.")
                if path == "/api/christmas-import":
                    preview_id = normalize_string(data.get("preview_id"), "Import preview", 100)
                    preview = IMPORT_PREVIEWS.pop(preview_id, None)
                    if not preview or preview[0] < time.time():
                        raise ApiError(410, "That import preview expired. Preview the workbook again.")
                    _, filename, orders, invalid_count = preview
                    timestamp = now_text()
                    imported = 0
                    duplicates = 0
                    for order in orders:
                        exists = db.execute("SELECT id FROM christmas_orders WHERE source_key=?", (order["source_key"],)).fetchone()
                        if exists:
                            duplicates += 1
                            continue
                        db.execute(
                            """INSERT INTO christmas_orders
                            (id, reporting_year, customer, mobile, items_json, order_total_cents, paid_cents,
                             balance_cents, delivery_date, status, source_file, source_sheet, source_table,
                             source_row, source_key, source_data_json, imported_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                str(uuid.uuid4()),
                                int(order["delivery_date"][:4]) if order["delivery_date"] else 2026,
                                order["customer"], order["mobile"], json.dumps(order["items"], ensure_ascii=False),
                                order["order_total_cents"], order["paid_cents"], order["balance_cents"],
                                order["delivery_date"], order["status"], Path(filename).name, order["source_sheet"],
                                order["source_table"], order["source_row"], order["source_key"],
                                json.dumps(order["source_data"], ensure_ascii=False), timestamp,
                            ),
                        )
                        imported += 1
                    db.execute(
                        "INSERT INTO imports (id, source_file, imported_at, imported_by, imported_count, duplicate_count, invalid_count) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (str(uuid.uuid4()), Path(filename).name, timestamp, user["id"], imported, duplicates, invalid_count),
                    )
                    db.commit()
                    self.send_json(200, {
                        "source_file": Path(filename).name,
                        "imported": imported,
                        "updated": 0,
                        "duplicates": duplicates,
                        "skipped": duplicates,
                        "invalid": invalid_count,
                        "detected_orders": len(orders),
                    })
                    return
        raise ApiError(404, "Not found.")

    def api_mutation(self, path: str, method: str) -> None:
        user = current_user(self)
        data = get_json(self) if method != "DELETE" else {}
        with connect() as db:
            with db:
                if path.startswith("/api/orders/"):
                    record_id = path.rsplit("/", 1)[-1]
                    order = db.execute("SELECT * FROM orders WHERE id = ? AND deleted_at IS NULL", (record_id,)).fetchone()
                    if not order:
                        raise ApiError(404, "Order not found.")
                    if method == "DELETE":
                        result = soft_delete(db, "orders", record_id)
                        db.commit()
                        self.send_json(200, result)
                        return
                    customer = normalize_string(data.get("customer"), "Customer", 80)
                    item = normalize_string(data.get("item"), "Order description", 100)
                    due_date = validate_date(data.get("due_date"), "Due date")
                    quantity = data.get("quantity")
                    if isinstance(quantity, bool) or not isinstance(quantity, (int, float)) or not math.isfinite(quantity) or quantity <= 0:
                        raise ApiError(400, "Quantity must be a positive number.")
                    order_total = parse_cents(data.get("order_total"), "Order total", required=True)
                    status = data.get("status")
                    if status not in STATUSES:
                        raise ApiError(400, "Select a valid order status.")
                    db.execute(
                        "UPDATE orders SET customer=?, item=?, due_date=?, quantity=?, order_total_cents=?, status=?, updated_at=? WHERE id=?",
                        (customer, item, due_date, quantity, order_total, status, now_text(), record_id),
                    )
                    db.commit()
                    self.send_json(200, {"ok": True})
                    return
                if path.startswith("/api/payments/"):
                    record_id = path.rsplit("/", 1)[-1]
                    payment = db.execute("SELECT * FROM payments WHERE id=? AND deleted_at IS NULL", (record_id,)).fetchone()
                    if not payment:
                        raise ApiError(404, "Payment not found.")
                    if method == "DELETE":
                        result = soft_delete(db, "payments", record_id)
                        db.commit()
                        self.send_json(200, result)
                        return
                    amount = parse_cents(data.get("amount"), "Payment amount")
                    received_date = validate_date(data.get("received_date"), "Payment received date")
                    payment_mode = validate_payment_mode(data.get("payment_mode"))
                    db.execute("UPDATE payments SET amount_cents=?, received_date=?, payment_mode=?, updated_at=? WHERE id=?", (amount, received_date, payment_mode, now_text(), record_id))
                    db.commit()
                    self.send_json(200, {"ok": True})
                    return
                if path.startswith("/api/expenses/"):
                    require_manager(user)
                    record_id = path.rsplit("/", 1)[-1]
                    expense = db.execute("SELECT * FROM expenses WHERE id=? AND deleted_at IS NULL", (record_id,)).fetchone()
                    if not expense:
                        raise ApiError(404, "Expense not found.")
                    if method == "DELETE":
                        result = soft_delete(db, "expenses", record_id)
                        db.commit()
                        self.send_json(200, result)
                        return
                    expense_date = validate_non_future_date(data.get("expense_date"), "Expense date") if user["role"] == "manager" else expense["expense_date"]
                    category = data.get("category")
                    if category not in CATEGORIES:
                        raise ApiError(400, "Select a valid expense category.")
                    description = normalize_string(data.get("description"), "Description", 200)
                    amount = parse_cents(data.get("amount"), "Amount")
                    payment_mode = validate_payment_mode(data.get("payment_mode"))
                    source_sheet = data.get("source_sheet") if expense["module"] == "christmas" else None
                    if expense["module"] == "christmas" and source_sheet not in {"Lynn", "Mom", "Outsourced"}:
                        raise ApiError(400, "Select Lynn, Mom, or Outsourced for this Christmas expense.")
                    db.execute("UPDATE expenses SET expense_date=?, category=?, description=?, amount_cents=?, payment_mode=?, source_sheet=?, updated_at=? WHERE id=?", (expense_date, category, description, amount, payment_mode, source_sheet, now_text(), record_id))
                    db.commit()
                    self.send_json(200, {"ok": True})
                    return
                if path == "/api/undo":
                    token = normalize_string(data.get("undo_token"), "Undo token", 100)
                    action = db.execute("SELECT * FROM undo_actions WHERE token=? AND expires_at>=?", (token, int(time.time()))).fetchone()
                    if not action:
                        raise ApiError(410, "Undo period has expired.")
                    table = action["record_type"]
                    if table not in {"orders", "payments", "expenses", "christmas_orders"}:
                        raise ApiError(400, "Undo action is invalid.")
                    db.execute(f"UPDATE {table} SET deleted_at=NULL, deleted_token=NULL WHERE id=?", (action["record_id"],))
                    db.execute("DELETE FROM undo_actions WHERE token=?", (token,))
                    db.commit()
                    self.send_json(200, {"ok": True})
                    return
        raise ApiError(404, "Not found.")

    def do_PUT(self) -> None:
        try:
            self.check_host()
            self.check_origin()
            self.api_put(urlparse(self.path).path)
        except ApiError as error:
            self.send_error_json(error)
        except sqlite3.Error:
            self.send_error_json(ApiError(500, "The local database could not save this change."))

    def api_put(self, path: str) -> None:
        user = current_user(self)
        if path != "/api/christmas-import-preview":
            raise ApiError(404, "Not found.")
        content_type = self.headers.get("Content-Type", "")
        boundary_match = re.search(r'boundary="?([^";]+)', content_type)
        if not content_type.startswith("multipart/form-data") or not boundary_match:
            raise ApiError(400, "Choose a Numbers workbook to import.")
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_NUMBERS_BYTES:
            raise ApiError(413, "The workbook is missing or larger than 30 MB.")
        body = self.rfile.read(length)
        boundary = boundary_match.group(1).encode()
        parts = body.split(b"--" + boundary)
        upload: bytes | None = None
        filename = ""
        for part in parts:
            if b"\r\n\r\n" not in part:
                continue
            headers, content = part.split(b"\r\n\r\n", 1)
            if b'name="workbook"' not in headers:
                continue
            match = re.search(rb'filename="([^"]+)"', headers)
            filename = match.group(1).decode("utf-8", "replace") if match else "Christmas orders.numbers"
            upload = content.removesuffix(b"\r\n")
            break
        if upload is None:
            raise ApiError(400, "Choose a Numbers workbook to import.")
        if not filename.lower().endswith(".numbers"):
            raise ApiError(400, "Select an Apple Numbers (.numbers) workbook.")
        with tempfile.NamedTemporaryFile(suffix=".numbers", delete=True) as temp:
            temp.write(upload)
            temp.flush()
            raw_rows = apple_numbers_rows(temp.name)
        orders, invalid_count = parse_workbook_rows(raw_rows, Path(filename).name)
        if not orders:
            raise ApiError(422, "No Christmas order rows were found. Verify the workbook's order tables and headers.")
        preview_id = secrets.token_urlsafe(24)
        IMPORT_PREVIEWS[preview_id] = (time.time() + 600, Path(filename).name, orders, invalid_count)
        self.send_json(200, {
            "preview_id": preview_id,
            "source_file": Path(filename).name,
            "detected_orders": len(orders),
            "invalid": invalid_count,
            "sheets": sorted({order["source_sheet"] for order in orders}),
            "sample": [
                {
                    "customer": order["customer"],
                    "items": order["items"],
                    "paid": order["paid_cents"] / 100,
                    "delivery_date": order["delivery_date"],
                    "source_sheet": order["source_sheet"],
                    "source_row": order["source_row"],
                }
                for order in orders[:8]
            ],
        })


def main() -> None:
    initialize_database()
    server = ThreadingHTTPServer((HOST, PORT), RequestHandler)
    print(f"Home Bakery Ledger running at http://{HOST}:{PORT}")
    print(f"SQLite database: {DATABASE}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Home Bakery Ledger.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
