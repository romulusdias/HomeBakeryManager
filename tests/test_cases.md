# Spec-based test cases

| ID | Requirement | Test case | Expected result | Automated coverage |
|---|---|---|---|---|
| PAY-01 | Payment and expense modes | Submit each of Cash, UPI, and Bank Transfer; reject blank or unsupported values. | The three listed values save; blank/invalid modes are rejected. | `test_payment_modes_accept_only_specified_values`; required form controls checked. |
| PAY-02 | Existing record compatibility | Open a database with existing payments and expenses before adding payment mode. | Migration preserves rows and leaves their unrecorded mode unknown. | `test_existing_database_migrates_payment_modes_without_losing_rows`. |
| PAY-03 | Visibility and exports | View receipts/expenses and download the regular month export. | Payment mode is visible and included in exported records. | Source-path changes; UI rendering/export reviewed. |
| XLS-01 | Christmas sheet totals | Add Lynn, Mom, and Outsourced expected/paid/balance/expense values. | Overall totals equal the exact paise sum of those three sheet rows. | `test_christmas_sheet_breakdown_sums_exactly_to_overall_totals`. |
| XLS-02 | Summary placement | Open the Christmas module. | Sheet breakdown appears above import and order details and includes an Overall total row. | Static UI assertions; table rendering reviewed. |
| EXP-01 | Expense date bounds | Create or edit an expense for today, a past date, and a future date. | Today/past save; future date is blocked in UI and rejected by API. | `test_expense_date_allows_today_and_past_but_rejects_future`. |
| EXP-02 | Home Baker expense date | Create a regular or Christmas expense as Home Baker using a past date, then try a future date. | Past/current date saves; future date is rejected. | API date-bound test; both expense forms are required/enabled in UI. |
| IMP-01 | Workbook summary rows | Import rows labeled Total, Left, and Done with product values present. | None appear as customer orders; Total supplies the sheet control amount. | `test_workbook_parser_skips_total_left_done_and_scales_real_rows_to_total`. |
| IMP-02 | Existing import repair | Start from a database containing imported summary rows and wrong sheet amounts. | Summary rows are retained but inactive; real-order totals reconcile exactly to the sheet control. | `test_repair_soft_deletes_summary_rows_and_reconciles_real_imports`. |
| IMP-03 | Imported list order | Load dated and undated Christmas orders. | Dated rows are ascending; undated rows appear last. | API assertion in `test_api_saves_and_returns_payment_modes_for_payment_and_both_expense_modules`. |
| EXP-03 | Christmas expense filter | Open Christmas expenses and select All months, then a named month. | Defaults to All months for the selected year; named month filters the list. | Default control assertion; filtering path reviewed. |
| UI-01 | Imported orders collapse | Toggle Imported order rows. | Rows expand/collapse, giving the rest of the page more room when collapsed. | `test_ui_has_required_payment_modes_all_month_default_and_collapsible_rows`. |
