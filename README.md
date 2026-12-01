# ElecStock

**Inventory management for electrical components, with deadline-aware demand forecasting.**

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3-000000?logo=flask&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-8%2B-4479A1?logo=mysql&logoColor=white)
![MongoDB](https://img.shields.io/badge/MongoDB-6%2B-47A248?logo=mongodb&logoColor=white)
![Tests](https://img.shields.io/badge/tests-45%20passing-brightgreen)

ElecStock tracks every part that comes into and goes out of a college electronics lab or robotics club. It calculates current stock from that history, manages suppliers and purchase orders, rates supplier delivery reliability, and forecasts next month's demand. The forecast is boosted when a project deadline is close.

Built as a DBMS course project (CD252IA, RV College of Engineering). The database itself enforces the rules through constraints, triggers, views, a stored procedure and least-privilege accounts.

![Dashboard](screenshots/report/B02_dashboard.png)

---

## Features

- **Stock from history:** stock is never stored. A view calculates it from the ledger of IN/OUT movements.
- **Over-issue protection:** a trigger stores any OUT larger than the stock on hand as `REJECTED`, so the attempt is kept for auditing.
- **Purchase orders:** create, add items, mark delivered. Delivery books the stock automatically.
- **Supplier reliability:** suppliers are ranked by average delay (delivered vs. promised date).
- **Demand forecast:** a stored procedure computes a 3-month moving average, ×1.3 when a project deadline is within 14 days. It is compared with Python exponential smoothing using MAE.
- **Specs and datasheet search:** MongoDB holds category-specific specs (resistor, capacitor, IC, LED) with full-text search.
- **Audit log:** triggers record every change with the user and time.
- **Security:** salted password hashing, CSRF tokens, login lockout (5 tries → 15 min), security headers, and a restricted MySQL account for the app.

## Tech stack

| Layer | Technology |
|---|---|
| Relational DB | MySQL 8+ (`mysql-connector-python`) |
| NoSQL DB | MongoDB 6+ (`pymongo`) |
| Backend | Python 3.10+, Flask 3 |
| Frontend | Jinja2 templates, Bootstrap 5, Chart.js |
| Testing | Python test scripts, Playwright |

## Database at a glance

- **10 tables in 3NF/BCNF:** `APP_USER`, `COMPONENT`, `SUPPLIER`, `COMPONENT_SUPPLIER`, `PROJECT`, `PURCHASE_ORDER`, `PO_ITEM`, `STOCK_MOVEMENT`, `FORECAST`, `AUDIT_LOG`
- **3 views:** `v_current_stock`, `v_low_stock`, `v_supplier_reliability`
- **8 triggers:** 1 integrity trigger (over-issue → REJECTED) and 7 audit triggers
- **1 stored procedure:** `sp_forecast_component(component_id)`
- **3 MySQL accounts:**
  - `inv`: schema owner
  - `elec_web`: used by the app; no DELETE, cannot edit the ledger or audit log
  - `elec_report`: read-only, views only

All SQL from Python is parameterized (`%s` placeholders), never built by joining strings.

<details>
<summary><b>ER diagram</b></summary>

![ER diagram](docs/er-diagram.png)

</details>

---

## Getting started

### 1. Install the databases

```bash
# macOS (Homebrew)
brew install mysql && brew services start mysql
brew tap mongodb/brew && brew install mongodb-community && brew services start mongodb-community
```

### 2. Create the MySQL schema owner

Run as MySQL root:

```sql
CREATE USER 'inv'@'localhost' IDENTIFIED BY 'inv_pass';
CREATE USER 'inv'@'127.0.0.1' IDENTIFIED BY 'inv_pass';
GRANT ALL ON *.* TO 'inv'@'localhost' WITH GRANT OPTION;
GRANT ALL ON *.* TO 'inv'@'127.0.0.1' WITH GRANT OPTION;
```

### 3. Install Python dependencies

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### 4. Create the schema and load sample data

```bash
mysql -uinv -pinv_pass -h127.0.0.1 < schema.sql
mysql -uinv -pinv_pass -h127.0.0.1 < security.sql
MYSQL_PORT=3306 .venv/bin/python seed.py
.venv/bin/python mongo_seed.py
```

Re-running these four commands resets everything to a clean state.

### 5. Run the app

```bash
MYSQL_PORT=3306 .venv/bin/python app.py
```

Open http://127.0.0.1:5050

The code defaults to MySQL on port **3307** (the development machine had another MySQL on 3306). Set `MYSQL_PORT=3306` for a normal install, as above.

**Demo logins**

| Username | Password | Role |
|---|---|---|
| `admin` | `admin123` | ADMIN |
| `member` | `member123` | MEMBER |
| `riya` | `riya123` | MEMBER |

These are local demo accounts created by `seed.py`. Change them before running anywhere public.

### Configuration

Connection settings are read from environment variables, with defaults in `db.py`:

`MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DB`, `MONGO_URI`, `MONGO_DB`, `SECRET_KEY`, `PORT`

---

## Tests

```bash
# 21 database tests: constraints, triggers, views, procedure, privileges, SQL injection
MYSQL_PORT=3306 .venv/bin/python test_db.py

# 24 browser tests (app must be running on a freshly seeded database)
pip install -r requirements-dev.txt
python -m playwright install chromium
python test_ui.py
```

All 45 tests pass.

---

## Project structure

```
inventory/
├── app.py              Flask routes, CSRF, login lockout, security headers
├── db.py               MySQL / MongoDB connection helpers (parameterized queries)
├── validators.py       Server-side validation + constraint-to-message mapping
├── forecasting.py      Moving average, exponential smoothing, MAE backtest
├── schema.sql          Tables, views, triggers, stored procedure
├── security.sql        Least-privilege MySQL accounts
├── seed.py             12 months of sample data (MySQL)
├── mongo_seed.py       Component spec documents + text index (MongoDB)
├── test_db.py          Database tests
├── test_ui.py          Playwright browser tests
├── capture_screens.py  Captures the screenshots below
├── templates/          Jinja2 pages
├── static/             CSS
└── screenshots/        App screenshots
```

---

## Screenshots

| Stock movement rejected by trigger | Demand forecast |
|---|---|
| ![Rejected](screenshots/report/B04_movement_rejected.png) | ![Forecast](screenshots/report/B07_forecast.png) |

| Component detail (MySQL + MongoDB) | Audit log |
|---|---|
| ![Detail](screenshots/report/B08_component_detail.png) | ![Audit](screenshots/report/B10_audit.png) |

---

## Roadmap

ElecStock is actively being improved. Done so far, and what's next:

- [x] Normalized schema (3NF/BCNF), views, triggers, stored procedure
- [x] Deadline-aware forecasting with MA vs. exponential smoothing comparison
- [x] MongoDB specs and full-text datasheet search
- [x] CSRF, login lockout, least-privilege MySQL accounts
- [x] 45 automated tests (database + browser)
- [ ] Row locking (`SELECT … FOR UPDATE`) so two people can't issue the last units at the same time
- [ ] Automatic reorder suggestions when stock falls below the reorder level
- [ ] Better forecasting (Holt-Winters / ARIMA) on real usage data
- [ ] Barcode / QR scanning for faster stock entry
- [ ] E-mail alerts for low stock and late deliveries
- [ ] Multi-location stock tracking

See [CHANGELOG.md](CHANGELOG.md) for what changed in each version.

## Authors

- Vishruth Kannalli (1RV24IS151)
- Vaibhav VS (1RV24IS142)

Department of Information Science and Engineering, RV College of Engineering, Bengaluru.
