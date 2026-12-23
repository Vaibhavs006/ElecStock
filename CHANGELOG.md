# Changelog

All notable changes to ElecStock are listed here, newest first.

## [1.3.0] – unreleased

### Added
- Show SQL: a switch that reveals the statements behind any page, marks transactions, and explains the triggers, views and ideas used
- Take out or put in several parts together: all of them, or none
- Undo for entries (your own, or any as admin). It adds an opposite entry that points to the original
- Project parts lists: what is missing, one-click ordering, and a filled-in take-out form
- Photos of parts, stored in MongoDB
- QR scanner inside the app, using the live camera or a photo
- "Lasts until" dates, stock value and project costs (estimates at the lowest supplier price)
- History page with filters; orders and the activity log are split into pages
- `migrations/1.3.0.sql` upgrades a v1.2.0 database
- The parts cabinet on Overview, Inventory and Take out: drawers that show stock levels, and can be tapped to add parts
- Project cards with progress, and a monthly use chart on every part's page
- 16 new tests (82 in total)

### Changed
- Reorder suggestions also cover the parts lists of upcoming projects
- Forecasts use the view `v_demand`, which leaves out transfers and undone entries

### Fixed
- The return address after signing in no longer accepts `/\\host` style links

## [1.2.0] – unreleased

### Added
- Reorder suggestions that create one purchase order per supplier
- Dashboard alerts for late deliveries, low stock and upcoming deadlines
- CSV and PDF exports of stock, movements, orders, reliability and forecast
- QR labels that open the movement form for a part
- Locations and transfers; stock is now checked at the location it is taken from
- `migrations/1.2.0.sql` upgrades a v1.1.0 database; existing stock goes to "Main Store"
- New Inventory page with search, filters and stock-level bars
- Open orders can be cancelled
- The search box also finds parts by number and name
- 14 new tests (66 in total)

### Changed
- The seasonal factor is learned from past deadline months (×1.3 is used until two exist)
- A month is seasonal only if the deadline is in it or up to 14 days later. Before, the month *after* a deadline was raised too, although usage drops then.
- The forecast averages complete months only, so running it early in a month no longer gives a low result
- Redesigned interface: sidebar, new colours and type, circuit symbols for each part type, forms in dialogs, plain wording, and layouts that work on a phone
- The take-out form shows what is available, and warns before you ask for too much
- The activity log is written in plain sentences
- Supplier reliability is now part of the Suppliers page
- Scripts moved out of the pages, so the security policy no longer allows inline scripts

## [1.1.0] – unreleased

### Fixed
- Simultaneous issues of the same part could push stock below zero. The stock trigger now locks the component row first.
- Marking a purchase order delivered and booking its stock is now one transaction, so a failure can't leave it half done. An order can't be delivered twice, or gain items while it is being delivered.

### Added
- Admin screens: edit a component, set supplier prices, add and edit projects, add users
- Audit triggers for suppliers, supplier prices, projects and new users
- `migrations/1.1.0.sql` upgrades an existing database without losing data
- 7 new tests, including a concurrency test (52 in total)

## [1.0.0] – 2026-12-01

First public release.

### Added
- MySQL schema: 10 tables (3NF/BCNF), 3 views, 8 triggers, stored procedure `sp_forecast_component`
- Stock derived from the movement ledger; over-issues stored as `REJECTED` by a trigger
- Purchase orders with delivery booking stock automatically
- Supplier reliability report (average delivery delay)
- Demand forecast: 3-month moving average with ×1.3 deadline factor, compared with exponential smoothing by MAE
- MongoDB component specs with full-text datasheet search
- Trigger-written audit log
- Security: salted password hashing, CSRF tokens, login lockout with admin unlock, security headers, least-privilege MySQL accounts
- Three-layer validation with database constraint names translated to plain messages
- 21 database tests and 24 Playwright browser tests
- Seed scripts with 12 months of sample data
