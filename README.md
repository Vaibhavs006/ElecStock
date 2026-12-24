# ElecStock

**Inventory management for electrical components, with deadline-aware demand forecasting.**

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3-000000?logo=flask&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-8%2B-4479A1?logo=mysql&logoColor=white)
![MongoDB](https://img.shields.io/badge/MongoDB-6%2B-47A248?logo=mongodb&logoColor=white)
![Tests](https://img.shields.io/badge/tests-82%20passing-brightgreen)

ElecStock tracks every part that comes into and goes out of a college electronics lab or robotics club. It calculates current stock from that history, manages suppliers and purchase orders, rates supplier delivery reliability, and forecasts next month's demand. The forecast is boosted when a project deadline is close.

Built as a DBMS course project (CD252IA, RV College of Engineering). The database itself enforces the rules through constraints, triggers, views, a stored procedure and least-privilege accounts.

![ElecStock in 30 seconds](docs/demo.webp)

[Download the video with sound](https://github.com/Vaibhavs006/ElecStock/raw/main/docs/demo.mp4)

![Dashboard](screenshots/report/B02_dashboard.png)

---

## Features

- **Show SQL:** one switch reveals the real queries behind any page, grouped into transactions, with the views and triggers they used and the ideas behind them.
- **The cabinet:** every part is a drawer that shows its own stock level. Tap drawers to take parts out.
- **Stock from history:** stock is never stored. A view calculates it from the ledger of IN/OUT movements.
- **Over-issue protection:** a trigger stores any OUT larger than the stock on hand as `REJECTED`, so the attempt is kept for auditing.
- **Safe under concurrency:** movements of the same part are processed one at a time, so simultaneous issues can't push stock below zero.
- **Purchase orders:** create, add items, mark delivered. Closing the order and booking its stock is one transaction.
- **Take out several parts at once:** if one is short, nothing is taken and you choose what to do.
- **Undo:** adds an opposite entry, so the history is never changed.
- **Project parts lists:** see what is missing, order it in one click, then take out what's ready.
- **Photos and QR scanner:** pictures of parts (stored in MongoDB), and scanning labels inside the app.
- **Run-out dates and costs:** when each part will run out, what the stock is worth, and what each project has used.
- **Reorder suggestions:** what to buy, how much and from whom, based on stock, open orders, the forecast, price and supplier delays. Creates the purchase orders in one click.
- **Alerts:** late deliveries, low stock and upcoming deadlines on the dashboard.
- **Locations:** stock per place (store, lab, shelf), with transfers that don't count as demand.
- **QR labels:** scan a drawer's label to open the movement form for that part.
- **Exports:** stock, movements, orders, reliability and forecast as CSV or PDF.
- **Admin screens:** edit components, set supplier prices, manage projects and deadlines, add users.
- **Supplier reliability:** suppliers are ranked by average delay (delivered vs. promised date).
- **Demand forecast:** a stored procedure averages the last 3 complete months, and raises months with a project deadline (or one up to 14 days later) by a factor learned from past deadline months. It is compared with Python exponential smoothing using MAE.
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

- **13 tables in 3NF/BCNF:** `PROJECT_PART`, `LOCATION`, `STOCK_TRANSFER`, `APP_USER`, `COMPONENT`, `SUPPLIER`, `COMPONENT_SUPPLIER`, `PROJECT`, `PURCHASE_ORDER`, `PO_ITEM`, `STOCK_MOVEMENT`, `FORECAST`, `AUDIT_LOG`
- **6 views:** `v_demand`, `v_component_price`, `v_location_stock`, `v_current_stock`, `v_low_stock`, `v_supplier_reliability`
- **18 triggers:** 1 integrity trigger (locks the component, over-issue → REJECTED) and 17 audit triggers
- **1 stored procedure:** `sp_forecast_component(component_id)`
- **3 MySQL accounts:**
  - `inv`: schema owner
  - `elec_web`: used by the app; cannot edit or delete stock history or the audit log (its only DELETE is on project parts lists)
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

Re-running these four commands **deletes all data** and starts from a clean state.

Already have a v1.0.0 database? Upgrade it and keep your data, running each file once, in order:

```bash
mysql -uinv -pinv_pass -h127.0.0.1 < migrations/1.1.0.sql
mysql -uinv -pinv_pass -h127.0.0.1 < migrations/1.2.0.sql
mysql -uinv -pinv_pass -h127.0.0.1 < migrations/1.3.0.sql
```

### 5. Run the app

```bash
MYSQL_PORT=3306 .venv/bin/python app.py
```

Open http://127.0.0.1:5050

The code defaults to MySQL on port **3307** (the development machine had another MySQL on 3306). Set `MYSQL_PORT=3306` for a normal install, as above.

**Scanning QR labels with a phone:** the phone must be on the same Wi-Fi. Start the app with this computer's address, then print the labels:

```bash
HOST=0.0.0.0 PUBLIC_URL=http://192.168.1.20:5050 .venv/bin/python app.py
```

Phones only allow a live camera on https addresses. Without https, the in-app scanner asks for a photo of the label instead.

Anyone on that network can then reach the login page, so change the demo passwords first.

**Demo logins**

| Username | Password | Role |
|---|---|---|
| `admin` | `admin123` | ADMIN |
| `member` | `member123` | MEMBER |
| `riya` | `riya123` | MEMBER |

These are local demo accounts created by `seed.py`. Change them before running anywhere public.

### Configuration

Connection settings are read from environment variables, with defaults in `db.py`:

`MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DB`, `MONGO_URI`, `MONGO_DB`, `SECRET_KEY`, `HOST`, `PORT`, `PUBLIC_URL`

---

## Tests

```bash
# 32 database tests: constraints, triggers, views, procedure, privileges, SQL injection, concurrency, forecast rules, undo
MYSQL_PORT=3306 .venv/bin/python test_db.py

# 50 browser tests (app must be running on a freshly seeded database)
pip install -r requirements-dev.txt
python -m playwright install chromium
python test_ui.py
```

All 82 tests pass.

---

## Project structure

```
inventory/
├── app.py              Flask routes, CSRF, login lockout, security headers
├── db.py               MySQL / MongoDB connection helpers (parameterized queries)
├── validators.py       Server-side validation + constraint-to-message mapping
├── planning.py         Reorder suggestions and alerts
├── audit_text.py       Turns audit log codes into plain sentences
├── sqlview.py          Records and explains the SQL behind each page (Show SQL)
├── photos.py           Part photos (MongoDB)
├── exports.py          CSV and PDF files
├── forecasting.py      Moving average, exponential smoothing, MAE backtest
├── schema.sql          Tables, views, triggers, stored procedure
├── security.sql        Least-privilege MySQL accounts
├── migrations/         Upgrades for existing databases (keeps data)
├── seed.py             12 months of sample data (MySQL)
├── mongo_seed.py       Component spec documents + text index (MongoDB)
├── test_db.py          Database tests
├── test_ui.py          Playwright browser tests
├── capture_screens.py  Captures the screenshots below
├── templates/          Jinja2 pages
├── static/             Styles and page scripts
└── screenshots/        App screenshots
```

---

## Screenshots

| Inventory | What to order |
|---|---|
| ![Inventory](screenshots/report/B13_inventory.png) | ![What to order](screenshots/report/B14_reorder.png) |

| Project parts list | Orders |
|---|---|
| ![Project](screenshots/report/B15_project.png) | ![Order](screenshots/report/B05_po_delivered.png) |

| Taking out too much is rejected | Demand forecast |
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
- [x] 82 automated tests (database + browser)
- [x] Row locking, so two people can't issue the last units at the same time
- [x] Purchase order delivery as a single transaction
- [x] Admin screens for components, supplier prices, projects and users
- [x] Reorder suggestions, alerts, CSV/PDF exports
- [x] QR labels and multi-location stock
- [x] Seasonal factor learned from past deadlines
- [ ] Better forecasting (Holt-Winters / ARIMA) on real usage data
- [ ] Send alerts by e-mail

See [CHANGELOG.md](CHANGELOG.md) for what changed in each version.

## Authors

- Vishruth Kannalli (1RV24IS151)
- Vaibhav VS (1RV24IS142)

Department of Information Science and Engineering, RV College of Engineering, Bengaluru.
