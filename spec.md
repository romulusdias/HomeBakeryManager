# Product specification: Home Bakery Ledger

**Status:** Confirmed product requirements; implementation must be brought into alignment
**Audience:** Product owner and implementation team
**Companion:** [intent.md](./intent.md)

This specification incorporates the owner's clarifications. The two modules are separate, the local SQLite database is authoritative, regular profitability is based on payments actually received, and the app does not calculate profitability per order.

## 1. Product and platform

- The product is an internal order and expense management tool for a home-baking business.
- The product has two modules with separate records and reporting:
  1. **Regular Orders & Expenses** — manually captured orders, payments received, non-Christmas expenses, and month/year-to-date reporting.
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
- Both accounts can set a new expense's date to today or a past date; the date defaults to today and future dates are rejected.
- Only the Manager can edit or delete a saved expense. The Manager may change its date to today or a past date.
- The permission restriction applies to expenses in both modules.
- No other role or permission difference is required.
- A user must be able to identify which account is signed in and explicitly sign out.

### Acceptance criteria

- Each account requires its own credentials.
- Both accounts can view the same orders, payments, expenses, and reports.
- Attempts by the Home Baker to edit/delete a saved expense are rejected by the local service, not merely hidden in the interface.
- Both accounts can select a past or current date when creating either expense type; the service rejects future dates. The Manager can edit saved expenses and set their dates to today or the past.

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
| Quantity | Required positive decimal number; defaults to 1. |
| Order total | Required full order amount in INR to two decimal places; it may be used to show an outstanding balance. |
| Status | One of `Planned`, `Baking`, `Ready`, `Completed`, or `Cancelled`; defaults to `Planned`. Do not add a completion date. |
| Created at | Creation timestamp. |

The order total is useful for showing an outstanding balance, but it is not the regular-business income metric. Monthly regular income is based only on payment receipts recorded as received. Do not show order-level profit, cost, or margin.

### Regular payment receipts

- Record payments received against regular orders as separate payment entries. Support multiple payments for an order, including partial payments.
- Each receipt has a unique ID, order ID, date actually received, amount in INR to two decimal places, payment mode (`Cash`, `UPI`, or `Bank Transfer`), and created-at timestamp.
- The payment date is the date the payment was received and determines the reporting month.
- Both accounts can view, add, edit, and delete regular payment records through the authenticated application.
- Payment records are visible with their order. A receipt can only be recorded as income when it has actually been received.
- Do not infer receipt of payment from an order being created, its due date, or its status.
- Payment mode is required for new and edited receipts and is shown with the receipt. Existing receipts without a recorded mode remain unknown until edited; do not infer a mode.

### Regular expenses

Regular expenses are captured separately from orders and payments. They are non-Christmas business expenses.

Each regular expense contains:

| Field | Requirement |
|---|---|
| ID | Unique identifier. |
| Date incurred | Required date, defaults to today, and cannot be in the future. Either account may set it to today or an earlier date when creating the expense. Only the Manager can edit a saved expense or change its date. |
| Category | `Raw materials`, `Salaries`, `Delivery`, `Advertising`, or `Miscellaneous`. These same categories apply in both modules. |
| Description | Required text describing the expense. |
| Amount | Required non-negative INR amount to two decimal places. |
| Payment mode | Required: `Cash`, `UPI`, or `Bank Transfer`. |
| Created at | Creation timestamp. |

- Both accounts can create a regular expense.
- Only the Manager can edit a saved expense, change its date, or delete it. Both accounts can select the date when creating it.
- Expenses can be listed and filtered by reporting year, month, and category. The month and year controls are shared by Regular Orders & Expenses lists and reports so the displayed orders, receipts, and expenses use a consistent period.

### Regular reporting period and report

- Provide a reporting-year selector and a month selector for Regular Orders & Expenses. The reporting year defaults to the current calendar year. The month defaults to the current calendar month and is restricted to the selected year.
- The month selector includes **All months**. When selected, show the full selected calendar year; do not combine records from other years. When a specific month is selected, show only that month within the selected year.
- On first opening the module, default to the current month of the current year. Keep the current month selected unless the user chooses another month or All months.
- The Regular Bake List defaults to the current month and year, and to All statuses. It provides year, month (including All months within the selected year), and status filters. Its available years start at 2026 and include later years only when a regular order exists in that year; do not show years before 2026.
- For a selected month, show payments actually received in that month, regular expenses incurred in that month broken down by category, total expenses, and monthly profitability.
- For **All months**, show the selected year's totals, with income and expenses grouped by month and category as useful, plus the year-to-date summary described below. The All months period covers January 1 through December 31 of the selected calendar year; the year-to-date figures within that view cover January 1 through today's date in the current year, and the full selected year for a past year.
- Monthly regular profitability is:

```text
regular income received = sum of regular payment receipts dated in the selected month
regular expenses = sum of regular expense records dated in the selected month
monthly regular profitability = regular income received - regular expenses
```

- Provide a distinct **Year to date** summary for regular income received, regular expenses, and net income (income received minus expenses). For the current calendar year, include records dated from January 1 through today, inclusive. For a selected past calendar year, show that calendar year's complete totals and identify the period as the selected year rather than current year-to-date.
- Year-to-date income is the sum of regular payment receipts by their actual received dates. Year-to-date expenses are the sum of regular expense records by their incurred dates. Show expenses by category and provide access to the contributing records.
- Label the reporting period and date basis clearly. Do not include future-dated records in the current year's year-to-date totals.

- Exclude all Christmas orders, Christmas payments, and Christmas expenses.
- Due dates do not determine the reporting period. No completion date is recorded or used.
- Show the orders and expense entries contributing to the selected period's totals.
- Do not calculate or display per-order profitability.

## 4. Module B: Christmas Orders & Expenses

### Christmas Orders 2026 Numbers import

- Import the owner's provided `.numbers` workbook, **Christmas Orders 2026.numbers**, as the source for Christmas orders.
- Import order records from the `Lynn`, `Mom`, and `Outsourced` sheets. All three sheets feed the combined Christmas orders list, with a filter for All, Lynn, Mom, or Outsourced.
- The provided workbook contains order tables with customer names, product/order quantity columns, and—in applicable tables—fields including `Paid`, `Balance`, and `Delivery Date`. Some order tables have different layouts. The workbook also contains non-order summaries and task/reference tables; do not import those as orders.
- Import the order data into the Christmas module, retaining the source sheet/table and source row for traceability.
- Map available source fields as follows:
  - Customer/name and optional mobile number to customer details.
  - Product/order columns and their quantities to the order description and quantity/line items.
  - Available order total, paid, balance, status, and delivery date to their corresponding source fields.
- Retain raw workbook values in source data for traceability. Do not relabel an order total or balance as money received.
- Normalize Christmas workbook amounts against each sheet's labeled control-total row. Detect the row by its label (the sheet name for Lynn/Mom, or `Consolidated` for Outsourced), not by a fixed row number, so inserting or moving rows does not change the result. Scale `Order Total`/`Cost`, `Paid`, and `Balance` proportionally to that control total, and correct cent-rounding residuals so imported order totals sum exactly to it. If a sheet has no recognized control row, use the established fallback conversion: Lynn 50%, Mom and Outsourced one-third.
- Treat `Order Total` as expected income, `Paid` as income received, and `Balance` as outstanding. If Balance is missing but Order Total is available, derive the due amount as Order Total minus Paid, floored at zero.
- Only amounts explicitly recorded in a `Paid`/received field count as received income. If a row has no paid amount, it contributes no received income until a payment is recorded.
- The workbook does not have a separate payment-received date. For imported paid amounts, use the row's **Delivery Date** as the date for assigning the received amount to the calendar reporting year. This is the agreed import rule; label the date basis as delivery date so it is not mistaken for a recorded payment date.
- Import all order rows across the workbook's order tables. Skip blank rows and non-order tables, and report skipped/invalid rows clearly.
- Ignore rows labeled `Total`, `Left`, or `Done` (case-insensitive) as summary rows, even when they contain product quantities. A `Total` row supplies that sheet's control amount; locate it by label wherever it appears and scale only real orders to it. Never import summary rows as customer orders.
- Sort imported Christmas orders by delivery/order date ascending, with undated rows after dated rows.
- The imported Christmas order list must identify imported data and show the source information. Christmas orders are not added to Regular Orders.
- Importing the workbook more than once must not silently duplicate orders. Identify duplicates and report imported, updated, skipped, and invalid counts. Do not overwrite manual corrections without clearly telling the user.
- Preserve a reference to the source file name and import time.

### Christmas expenses

Christmas expenses are entered separately in the Christmas Orders & Expenses module and never become regular expenses.
Every Christmas expense is assigned to Lynn, Mom, or Outsourced so income and expenses can be summarized separately for each sheet.

Use the same fields and categories as Regular Expenses:

- Date incurred.
- Category: `Raw materials`, `Salaries`, `Delivery`, `Advertising`, or `Miscellaneous`.
- Description.
- Amount in INR to two decimal places.
- Payment mode: `Cash`, `UPI`, or `Bank Transfer`.
- Creation timestamp.

The same permission rules apply: both accounts can create and set the new expense date; only the Manager can edit or delete a saved expense. Expense dates default to today, accept past dates, and cannot be future dates, including through direct API requests. The expense list defaults to the current month and year and provides month and year filters (All months is limited to the selected year).

### Calendar-year Christmas summary

- Provide a yearly view grouped by calendar year.
- Show imported order details and order totals, where supplied, separately from received income.
- Show overall expected income, income received, balance due, and expenses. Provide a per-sheet summary of expected income, received income, balance due, and expenses.
- Place the per-sheet summary at the top of the Christmas module, above import and order details. Include Lynn, Mom, Outsourced, and an overall row. Calculate the overall expected, received, balance-due, and expense figures by summing the three sheet rows so each breakdown reconciles exactly to the existing overall totals in paise.
- Show Christmas payments explicitly marked `Paid`/received, assigned to the year using the imported row's Delivery Date.
- Show Christmas expenses by category and total for the selected year.
- Christmas expense entry defaults to today's date; either account may set it to today or a past date when creating it, and future dates are rejected. The Manager can later edit a saved expense date to today or a past date. The Christmas expense list defaults to All months for the selected calendar year and can be filtered to one month.
- The Christmas imported-order rows can be expanded or collapsed so collapsing them frees page space for other module sections.
- Do not calculate Christmas profitability unless the owner later requests it.
- Exclude all Regular Orders, regular payments, and regular expenses.

## 5. Orders, payments, and deletion

- Each module only shows its own records. Regular and Christmas data must never be combined in lists, filters, exports, or reports.
- Regular order rows show customer, item/order description, quantity, due date, status, required order total, and received payment/balance information. Do not show per-order profit.
- Christmas order rows show imported source information, products and quantities, available order totals, paid amounts, balances, and delivery date.
- Order lists are filterable by status and sorted newest first by default.
- Do not store or require an order completion date. `Completed` is a status only and does not imply a date field.
- Any destructive delete action requires explicit confirmation and provides an undo option after deletion.
- Undo restores the record and recalculates affected reports. If a record is deleted permanently after the undo period, its source and audit requirements remain subject to the local implementation's retention policy.

## 6. Calculations and reporting

- Use integer paise for monetary summations and subtraction; display INR to two decimal places.
- Regular profitability is received regular payment receipts minus regular expenses for the selected reporting period (month, selected calendar year, or current-year-to-date through today).
- Do not use order totals, due dates, order status, or Christmas data as substitutes for payments actually received in the regular monthly calculation.
- A negative monthly result is valid and must be displayed as a loss.
- The required order total less received payments may be shown as an outstanding balance; this is not profit.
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

- Required fields are validated before saving. Quantities are positive numbers; money values are finite and non-negative with no more than two fractional digits.
- Payment mode is required for newly created or edited payment and expense records and must be one of `Cash`, `UPI`, or `Bank Transfer`.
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
- Two separate accounts (Home Baker and Manager). Both can choose a past/current expense date at creation; editing/deleting saved expenses remains Manager-only.
- Native `.numbers` Christmas workbook import; its order tables contain Christmas orders.
- Calendar year for Christmas reporting.
- Christmas order fields include customer name, order/product, and quantity; import available payment/order data from the workbook.
- Same expense categories in both modules: raw materials, salaries, delivery, advertising, miscellaneous.
- Past/current expense dates at creation for either account; Manager-only editing/deletion of saved expenses.
- Use due dates for order planning; do not add a completion date.
- Regular profitability uses payments actually received, not order totals.
- INR.
- All listed insight types are in scope.
- Regular reporting defaults to the current month and supports selecting a month or All months within a selected calendar year; year-to-date income and expense reporting is required.
- Downloadable regular monthly data export is required.
- Deletion requires both confirmation and undo.
- For the provided Christmas workbook, use Delivery Date to assign its `Paid` amount to a calendar year because it has no separate payment-received date.

Implementation details still to choose without changing the product behavior:

- Native `.numbers` parsing/library approach and how the import UI previews differing order-table layouts.
- Exact duplicate detection key and how to reconcile the same source row on re-import.
- Downloadable export formats and undo duration.
- Local service implementation language/framework, port, and filesystem path for the SQLite file.
