-- =====================================================================
-- Least-privilege MySQL accounts for ElecStock.
-- Run AFTER schema.sql, as the schema owner (inv), which holds GRANT OPTION.
--
--   inv          schema owner: creates tables, views, triggers, procedure.
--                Triggers and sp_forecast_component run with ITS rights
--                (SQL SECURITY DEFINER), so they can write AUDIT_LOG/FORECAST
--                even though the web account cannot.
--   elec_web     the account Flask connects as. No DELETE except on
--                project parts lists, no UPDATE
--                on the stock ledger, no write access to AUDIT_LOG/FORECAST.
--   elec_report  read-only access to the four reporting views only.
-- =====================================================================
DROP USER IF EXISTS 'elec_web'@'localhost', 'elec_web'@'127.0.0.1',
                    'elec_report'@'localhost', 'elec_report'@'127.0.0.1';

CREATE USER 'elec_web'@'localhost'    IDENTIFIED BY 'elec_web_pass';
CREATE USER 'elec_web'@'127.0.0.1'    IDENTIFIED BY 'elec_web_pass';
CREATE USER 'elec_report'@'localhost' IDENTIFIED BY 'elec_report_pass';
CREATE USER 'elec_report'@'127.0.0.1' IDENTIFIED BY 'elec_report_pass';

-- ---------- elec_web (the application) ----------
-- read
GRANT SELECT ON inventory_db.* TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
-- create master data and transactions
GRANT INSERT ON inventory_db.COMPONENT      TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT INSERT ON inventory_db.SUPPLIER       TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT INSERT ON inventory_db.PURCHASE_ORDER TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT INSERT ON inventory_db.PO_ITEM        TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT INSERT ON inventory_db.STOCK_MOVEMENT TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
-- column-level UPDATE only where the workflow needs it
GRANT UPDATE (delivered_date, status)       ON inventory_db.PURCHASE_ORDER TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT UPDATE (quantity)                     ON inventory_db.PO_ITEM        TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT UPDATE (failed_logins, locked_until)  ON inventory_db.APP_USER       TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
-- admin screens: users, projects, supplier prices, component details
GRANT INSERT ON inventory_db.APP_USER           TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT INSERT ON inventory_db.PROJECT            TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT INSERT ON inventory_db.COMPONENT_SUPPLIER TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT UPDATE (name, team, deadline_date)       ON inventory_db.PROJECT            TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT UPDATE (unit_price)                      ON inventory_db.COMPONENT_SUPPLIER TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT UPDATE (name, category, reorder_level)   ON inventory_db.COMPONENT          TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
-- storage locations and transfers between them
GRANT INSERT ON inventory_db.LOCATION           TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT INSERT ON inventory_db.STOCK_TRANSFER     TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
-- project parts lists. The only DELETE the app has: a plan can change, the stock history cannot
GRANT INSERT, DELETE ON inventory_db.PROJECT_PART TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT UPDATE (quantity) ON inventory_db.PROJECT_PART TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
-- forecast is written only through the stored procedure
GRANT EXECUTE ON PROCEDURE inventory_db.sp_forecast_component TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';

-- ---------- elec_report (read-only reporting) ----------
GRANT SELECT ON inventory_db.v_current_stock        TO 'elec_report'@'localhost', 'elec_report'@'127.0.0.1';
GRANT SELECT ON inventory_db.v_low_stock            TO 'elec_report'@'localhost', 'elec_report'@'127.0.0.1';
GRANT SELECT ON inventory_db.v_supplier_reliability TO 'elec_report'@'localhost', 'elec_report'@'127.0.0.1';
GRANT SELECT ON inventory_db.v_location_stock       TO 'elec_report'@'localhost', 'elec_report'@'127.0.0.1';
