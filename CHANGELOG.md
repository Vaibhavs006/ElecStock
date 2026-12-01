# Changelog

All notable changes to ElecStock are listed here, newest first.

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
