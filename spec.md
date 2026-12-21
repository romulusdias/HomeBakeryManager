# Product specification: Home Bakery Ledger

**Status:** Confirmed product requirements; implementation must be brought into alignment
**Audience:** Product owner and implementation team
**Companion:** [intent.md](./intent.md)

This specification incorporates the owner's clarifications. The two modules are separate, the local SQLite database is authoritative, regular profitability is monthly and based on payments actually received, and the app does not calculate profitability per order.

## 1. Product and platform

- The product is an internal order and expense management tool for a home-baking business.
- The product has two modules with separate records and reporting:
  1. **Regular Orders & Expenses** — manually captured orders, payments received, non-Christmas expenses, and monthly profitability.
  2. **Christmas Orders & Expenses** — orders imported from the owner's Numbers workbook, Christmas expenses, and calendar-year summaries.
- Run the app using a local service backed by a `.sqlite` database file. The SQLite database is authoritative; browser local storage is not the primary store.
- Use INR (₹) for all monetary values.
- The local service and its database are shared by two login accounts: one for the home baker and one for the manager. Both accounts have the same access unless a manager-only expense permission below explicitly restricts an action.
- The system is an operational estimate, not audited accounting or tax software.

### SQLite and local-service acceptance criteria

- Run the application through its local service; do not require an in-browser SQLite database.
- Orders, payment receipts, expenses, accounts, and imported Christmas order data persist in SQLite across browser reloads and service restarts.
- Both accounts access the same SQLite-backed business data through authenticated sessions.
- The SQLite database file is stored locally, not in a cloud service. The app identifies the configured location and reports database read/write errors without claiming a failed change was saved.
- Database schema changes are versioned and safely migrated. Initialization, imports, and migrations must not silently overwrite or discard existing records.
- Store passwords using an appropriate one-way password hash; never store or log plaintext passwords. Do not ship with a shared default password.

## 2. Accounts and permissions

- Provide two separate accounts: **Home Baker** and **Manager**.
- Both accounts have the same general access to orders, payments, reports, imports, and business data.
- The Manager has exclusive permission to edit or delete expense records and to set or change an expense date.
- The Home Baker can create an expense, but its date defaults to the current date and the Home Baker cannot change that date or edit/delete the expense afterward.
- The permission restriction applies to expenses in both modules.
- No other role or permission difference is required.
- A user must be able to identify which account is signed in and explicitly sign out.

### Acceptance criteria

- Each account requires its own credentials.
- Both accounts can view the same orders, payments, expenses, and reports.
- Attempts by the Home Baker to edit/delete an expense or change its date are rejected by the local service, not merely hidden in the interface.
- The Manager can set expense dates and edit/delete expenses in either module.

## 3. Module A: Regular Orders & Expenses

### Regular order capture

Regular orders are manually entered in this module. The app captures the order; it does not calculate per-order cost or profitability.

Each regular order contains:

| Field | Requirement |
|---|---|
| ID | Unique identifier. |
| Customer | Required trimmed text; maximum 80 characters. |
| Item/order description | Required trimmed text; maximum 100 characters. |
| Due date | Required calendar date. |
| Quantity | Required positive whole number; defaults to 1. |
| Order total | Optional full order amount in INR to two decimal places. When present, it may be used to show an outstanding balance. |
| Status | One of `Planned`, `Baking`, `Ready`, `Completed`, or `Cancelled`; defaults to `Planned`. Do not add a completion date. |
| Created at | Creation timestamp. |

The order total is useful for showing an outstanding balance, but it is not the regular-business income metric. Monthly regular income is based only on payment receipts recorded as received. Do not show order-level profit, cost, or margin.

### Regular payment receipts

- Record payments received against regular orders as separate payment entries. Support multiple payments for an order, including partial payments.
- Each receipt has a unique ID, order ID, date actually received, amount in INR to two decimal places, and created-at timestamp.
- The payment date is the date the payment was received and determines the reporting month.
- Both accounts can view, add, edit, and delete regular payment records through the authenticated application.
- Payment records are visible with their order. A receipt can only be recorded as income when it has actually been received.
- Do not infer receipt of payment from an order being created, its due date, or its status.
- Payment method is not required by the current specification.

### Regular expenses

Regular expenses are captured separately from orders and payments. They are non-Christmas business expenses.

Each regular expense contains:

| Field | Requirement |
|---|---|
| ID | Unique identifier. |
| Date incurred | Required date; manager may set or change it. Home Baker-created expenses default to today's date. |
| Category | `Raw materials`, `Salaries`, `Delivery`, `Advertising`, or `Miscellaneous`. These same categories apply in both modules. |
| Description | Required text describing the expense. |
| Amount | Required non-negative INR amount to two decimal places. |
| Created at | Creation timestamp. |

- Both accounts can create a regular expense.
- Only the Manager can change its date, edit it, or delete it.
- Expenses can be listed and filtered by month and category.

### Monthly Regular report

- Provide a report for each selected calendar month.
- Show payments actually received in that month, regular expenses incurred in that month broken down by category, total expenses, and monthly profitability.
- Monthly regular profitability is:

```text
regular income received = sum of regular payment receipts dated in the selected month
regular expenses = sum of regular expense records dated in the selected month
monthly regular profitability = regular income received - regular expenses
```

- Exclude all Christmas orders, Christmas payments, and Christmas expenses.
- Due dates do not determine the reporting month. No completion date is recorded or used.
- Show the orders and expense entries contributing to the selected month's totals.
- Do not calculate or display per-order profitability.

## 4. Module B: Christmas Orders & Expenses

### Christmas Orders 2026 Numbers import

- Import the owner's provided `.numbers` workbook, **Christmas Orders 2026.numbers**, as the source for Christmas orders.
- All order records in its order tables are Christmas orders and belong to the calendar reporting year 2026.
- The provided workbook contains order tables with customer names, product/order quantity columns, and—in applicable tables—fields including `Paid`, `Balance`, and `Delivery Date`. Some order tables have different layouts. The workbook also contains non-order summaries and task/reference tables; do not import those as orders.
- Import the order data into the Christmas module, retaining the source sheet/table and source row for traceability.
- Map available source fields as follows:
  - Customer/name and optional mobile number to customer details.
  - Product/order columns and their quantities to the order description and quantity/line items.
  - Available order total, paid, balance, status, and delivery date to their corresponding source fields.
- Preserve the workbook's original source values for imported financial fields. Do not relabel an order total or balance as money received.
- Only amounts explicitly recorded in a `Paid`/received field count as received income. If a row has no paid amount, it contributes no received income until a payment is recorded.
- The workbook does not have a separate payment-received date. For imported paid amounts, use the row's **Delivery Date** as the date for assigning the received amount to the calendar reporting year. This is the agreed import rule; label the date basis as delivery date so it is not mistaken for a recorded payment date.
- Import all order rows across the workbook's order tables. Skip blank rows and non-order tables, and report skipped/invalid rows clearly.
- The imported Christmas order list must identify imported data and show the source information. Christmas orders are not added to Regular Orders.
- Importing the workbook more than once must not silently duplicate orders. Identify duplicates and report imported, updated, skipped, and invalid counts. Do not overwrite manual corrections without clearly telling the user.
- Preserve a reference to the source file name and import time.

### Christmas expenses

Christmas expenses are entered separately in the Christmas Orders & Expenses module and never become regular expenses.

Use the same fields and categories as Regular Expenses:

- Date incurred.
- Category: `Raw materials`, `Salaries`, `Delivery`, `Advertising`, or `Miscellaneous`.
- Description.
- Amount in INR to two decimal places.
- Creation timestamp.

The same permission rules apply: both accounts can create; only the Manager can set/change an expense date, edit, or delete an expense. Expenses can be filtered by calendar year and category.

### Calendar-year Christmas summary

- Provide a yearly view grouped by calendar year.
- Show imported order details and order totals, where supplied, separately from received income.
- Show Christmas payments explicitly marked `Paid`/received, assigned to the year using the imported row's Delivery Date.
- Show Christmas expenses by category and total for the selected year.
- Do not calculate Christmas profitability unless the owner later requests it.
- Exclude all Regular Orders, regular payments, and regular expenses.

## 5. Orders, payments, and deletion

- Each module only shows its own records. Regular and Christmas data must never be combined in lists, filters, exports, or reports.
- Regular order rows show customer, item/order description, quantity, due date, status, order total if supplied, and received payment/balance information if an order total is recorded. Do not show per-order profit.
- Christmas order rows show imported source information, products and quantities, available order totals, paid amounts, balances, and delivery date.
- Order lists are filterable by status and sorted newest first by default.
- Do not store or require an order completion date. `Completed` is a status only and does not imply a date field.
- Any destructive delete action requires explicit confirmation and provides an undo option after deletion.
- Undo restores the record and recalculates affected reports. If a record is deleted permanently after the undo period, its source and audit requirements remain subject to the local implementation's retention policy.

## 6. Calculations and reporting

- Use integer paise for monetary summations and subtraction; display INR to two decimal places.
- Monthly regular profitability is received regular payment receipts minus regular expenses for the selected month.
- Do not use order totals, due dates, order status, or Christmas data as substitutes for payments actually received in the regular monthly calculation.
- A negative monthly result is valid and must be displayed as a loss.
- The order total less received payments may be shown as an outstanding balance when the order total is known; this is not profit.
- Christmas reporting shows order source totals, paid amounts, balances, and expenses separately. It does not report Christmas profitability.

### Acceptance examples

For a regular calendar month with two regular payment receipts of ₹1,000.00 and ₹500.00 and non-Christmas expenses of ₹200.00:

- Regular income received is ₹1,500.00.
- Monthly expenses are ₹200.00.
- Monthly regular profitability is ₹1,300.00.
- An unpaid order total does not count as income received.
- Christmas records do not change these figures.

For an imported Christmas order with ₹2,000.00 in `Paid` and a Delivery Date in 2026:

- The order is included in Christmas received income for 2026, labelled as an amount from the workbook's `Paid` field and assigned using Delivery Date.
- It is excluded from all regular monthly reports.

## 7. Trends and insights

Provide explainable, record-backed insights for:

- Repeat customers.
- Popular products/items.
- Average order value.
- Month-over-month expense changes.
- Order activity and income/expense trends.

Regular insights use regular data only and identify their month or comparison period. Christmas insights use Christmas data only and identify the calendar year. Show the underlying period and records/aggregates used; insights are descriptive, not guaranteed predictions.

## 8. Monthly exports and backups

- Provide a downloadable export for a selected regular month, including the report summary and the underlying regular orders, actual payment receipts, and expenses used to calculate it.
- Provide a downloadable backup/export of that month's data. The export must preserve record relationships and module identity so it can be restored or reconciled without mixing Christmas data into regular records.
- Clearly identify the export period, currency, module, and the Christmas delivery-date basis for any imported Christmas paid amounts if included in a Christmas export.
- Export and restore operations must report failures and must not silently overwrite existing records.
- A full SQLite database backup and restore workflow is not required by the owner's monthly-export clarification unless separately approved.
- Export file format and whether a Christmas-year export is also required remain implementation details to confirm; the regular monthly report/export is required.

## 9. Validation, security, and accessibility

- Required fields are validated before saving. Quantities are positive whole numbers; money values are finite and non-negative with no more than two fractional digits.
- Render customer and order text as text, not executable markup.
- Protect local service write operations with authentication and enforce permissions on the service, not only in the interface.
- Spreadsheet import validates the file and row mappings before saving. Report invalid rows; do not claim a complete import when only some rows were stored.
- Database, authentication, validation, import, and save errors are explicitly shown. Do not silently discard unsaved input or return success-shaped failures.
- Database migrations preserve existing data or stop with an actionable error.
- Forms have visible labels, required fields are marked, and success/error messages are accessible to assistive technology.
- All controls work with a keyboard; responsive tables may scroll horizontally on smaller screens.

## 10. Confirmed decisions and remaining implementation details

Confirmed by the owner:

- Local service and local `.sqlite` database, not in-browser SQLite.
- Two separate accounts (Home Baker and Manager), with the explicit Manager-only expense date/edit/delete exception.
- Native `.numbers` Christmas workbook import; its order tables contain Christmas orders.
- Calendar year for Christmas reporting.
- Christmas order fields include customer name, order/product, and quantity; import available payment/order data from the workbook.
- Same expense categories in both modules: raw materials, salaries, delivery, advertising, miscellaneous.
- Manager-only expense date changes and expense editing/deletion.
- Use due dates for order planning; do not add a completion date.
- Regular profitability uses payments actually received, not order totals.
- INR.
- All listed insight types are in scope.
- Monthly regular reporting and downloadable monthly data export are required.
- Deletion requires both confirmation and undo.
- For the provided Christmas workbook, use Delivery Date to assign its `Paid` amount to a calendar year because it has no separate payment-received date.

Implementation details still to choose without changing the product behavior:

- Native `.numbers` parsing/library approach and how the import UI previews differing order-table layouts.
- Exact duplicate detection key and how to reconcile the same source row on re-import.
- Downloadable export formats and undo duration.
- Local service implementation language/framework, port, and filesystem path for the SQLite file.
