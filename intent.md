# Product intent

## Purpose

Home Bakery Ledger is a small, approachable order and expense tracker for a home baking business. It helps the baker keep customer orders in one place, track monthly non-Christmas expenses, and calculate monthly profitability from regular payments actually received minus those expenses. Profitability is not calculated per order. The app should also identify trends in orders, costs, and customer behavior to help the business make informed decisions.
## Primary users

The users are the home baker and a manager, each with a separate account accessing the same locally hosted application and business database. They have the same general access; only the manager can change expense dates or edit/delete expenses. The app is not for customers to place orders.

## The problem to solve

Order details and expenses are easy to scatter across messages, notes, and memory. A baker needs a quick way to record what is due and the income from orders, track business expenses separately, and understand monthly regular-business profitability. The business also needs insights on customer behavior and spending trends.

## Product principles

- **Useful at a glance:** show order status and monthly income, expenses, and estimated regular-business profitability.
- **Baker-friendly:** keep order entry short and use familiar language.
- **Keep orders simple:** capture order details and income without requiring per-order costs or profit calculations.
- **Monthly regular reporting:** calculate regular-business profitability from regular payments actually received minus non-Christmas expenses.
- **Separate Christmas tracking:** keep Christmas orders and their expenses separate from regular-business reporting. Import Christmas orders from the provided Numbers workbook and track Christmas expenses in the app.
- **Private by default:** keep business data in a locally hosted service backed by a local SQLite database.
- **Small and dependable:** use the simplest reliable application setup that supports the required SQLite database.

## Intended outcome

For each order, the baker can answer:

1. What am I making, for whom, and when is it due?
2. What income has been recorded for this order?

For the regular business, the users can see monthly payments actually received, non-Christmas expenses, and the resulting monthly profitability. Christmas orders and expenses are shown separately by calendar year and do not affect regular-business profitability. Per-order profitability is not calculated.

## Initial scope

The first release focuses on regular order capture, separate regular and Christmas expense tracking, monthly regular-business profitability, and yearly Christmas income/expense tracking. It is an internal management tool, not a storefront or accounting system.

## Out of scope for the initial release

- Customer-facing catalogue, checkout, or payment processing.
- Customer accounts, remote hosting, or cloud synchronization.
- Per-order profitability, ingredient inventory, recipe costing, supplier management, or automatic price suggestions.
- Tax filing, invoicing, bookkeeping, or a claim that calculated figures are audited financial results.
- Automatic backups beyond the required downloadable monthly data export.

See [spec.md](./spec.md) for confirmed requirements, acceptance criteria, and remaining implementation details.
