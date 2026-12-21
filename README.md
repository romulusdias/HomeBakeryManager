# Home Bakery Ledger

The Home Bakery Ledger is a local order, payment, and expense manager for a home-baking business. Its confirmed product requirements are in [intent.md](./intent.md) and [spec.md](./spec.md).

## Requirements

- macOS with Python 3.11 or later.
- The `numbers-parser` package and its system Snappy library are needed for native `.numbers` import.
- Apple Numbers is not required by the app to parse imports.

## Run the application

1. Install the system Snappy library if it is not already present: `brew install snappy`.
2. Open a terminal in this project folder and install Python dependencies: `python3 -m pip install -r requirements.txt`.
3. Run `python3 server.py`.
4. Open <http://127.0.0.1:8765> in a browser.
5. On first launch, set different passwords (12+ characters) for the **Home Baker** and **Manager** accounts. Keep them safe; this local app does not provide password recovery.

Stop the server with `Ctrl+C`. The service binds to loopback only; it is not exposed to the network.

## Database and security

- SQLite is the source of truth. By default, the database is stored at `data/home-bakery.sqlite`.
- Set `HOME_BAKERY_DATABASE` to choose another local database file, or `HOME_BAKERY_PORT` to choose another local port.
- Account password hashes and sessions are stored in SQLite. Session cookies are HttpOnly and SameSite strict.
- Both accounts can manage orders and payment receipts. Both can add expenses; only the Manager can change expense dates, edit expenses, or delete them.
- Deleted records can be restored using the Undo action for 60 seconds. Records are soft-deleted in SQLite.
- The database file contains business and customer data. Protect the computer and make your own secure backups.

## Modules

### Regular Orders & Expenses

- Record regular orders with customer, item, due date, quantity, optional order total, and status.
- Record actual payment receipts separately; multiple/partial payments are supported.
- Capture non-Christmas expenses in the categories Raw materials, Salaries, Delivery, Advertising, and Miscellaneous.
- Review monthly payments received minus regular expenses. Order totals and statuses are not treated as received income, and the app does not calculate per-order profit.
- Download a JSON data export for a selected month, including the report totals and the contributing orders, payment receipts, and expenses.

### Christmas Orders & Expenses

- Preview and import Christmas order tables directly from `.numbers` workbooks.
- Imported `Paid` values are treated as received amounts and assigned to a calendar year using the row's Delivery Date. Order totals and balances remain separate from received income.
- Track Christmas expenses using the same categories as regular expenses.
- Review Christmas orders, paid amounts, balances, and expenses by calendar year. Christmas profitability is not calculated.

The importer skips non-order tables, preserves source sheet/table/row details, previews rows before import, and reports added, updated, skipped/duplicate, and invalid row counts. Existing records are not overwritten on re-import. The provided 2026 workbook includes different order-table layouts; check the preview before confirming each import.

## Product definition

- [intent.md](./intent.md): product purpose and users.
- [spec.md](./spec.md): requirements and acceptance criteria.

The app is an operational management tool, not audited accounting or tax software.
