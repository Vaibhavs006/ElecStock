-- =====================================================================
-- Inventory Management System for Electrical Components
-- MySQL 8+ DDL: tables (3NF), views, triggers, stored procedure
-- =====================================================================
DROP DATABASE IF EXISTS inventory_db;
CREATE DATABASE inventory_db CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE inventory_db;

-- ---------------------------------------------------------------------
-- TABLES
-- ---------------------------------------------------------------------
CREATE TABLE APP_USER (
    user_id       INT AUTO_INCREMENT PRIMARY KEY,
    username      VARCHAR(50)  NOT NULL UNIQUE,
    role          ENUM('ADMIN','MEMBER') NOT NULL DEFAULT 'MEMBER',
    password_hash VARCHAR(255) NOT NULL,
    failed_logins INT NOT NULL DEFAULT 0,
    locked_until  DATETIME NULL,
    CONSTRAINT chk_username_format CHECK (REGEXP_LIKE(username, '^[a-z][a-z0-9_]{2,49}$')),
    CONSTRAINT chk_password_hashed CHECK (password_hash LIKE 'scrypt:%' OR password_hash LIKE 'pbkdf2:%'),
    CONSTRAINT chk_failed_logins CHECK (failed_logins BETWEEN 0 AND 100)
);

CREATE TABLE COMPONENT (
    component_id  INT AUTO_INCREMENT PRIMARY KEY,
    part_number   VARCHAR(50)  NOT NULL,
    name          VARCHAR(120) NOT NULL,
    category      VARCHAR(40)  NOT NULL,
    reorder_level INT NOT NULL DEFAULT 0,
    CONSTRAINT uq_component_part_number UNIQUE (part_number),
    CONSTRAINT chk_reorder_nonneg CHECK (reorder_level >= 0),
    CONSTRAINT chk_part_number_format CHECK (REGEXP_LIKE(part_number, '^[A-Z0-9][A-Z0-9.-]{2,49}$', 'c')),
    CONSTRAINT chk_category CHECK (category IN ('Resistor','Capacitor','IC','LED','Transistor','Other'))
);

CREATE TABLE SUPPLIER (
    supplier_id INT AUTO_INCREMENT PRIMARY KEY,
    name        VARCHAR(120) NOT NULL,
    phone       VARCHAR(30),
    email       VARCHAR(120),
    CONSTRAINT chk_supplier_email CHECK (email IS NULL OR email = '' OR REGEXP_LIKE(email, '^[^@ ]+@[^@ ]+[.][a-z]{2,}$')),
    CONSTRAINT chk_supplier_phone CHECK (phone IS NULL OR phone = '' OR REGEXP_LIKE(phone, '^[+]?[0-9 -]{7,20}$'))
);

CREATE TABLE COMPONENT_SUPPLIER (
    component_id INT NOT NULL,
    supplier_id  INT NOT NULL,
    unit_price   DECIMAL(10,2) NOT NULL,
    PRIMARY KEY (component_id, supplier_id),
    CONSTRAINT fk_cs_component FOREIGN KEY (component_id) REFERENCES COMPONENT(component_id) ON DELETE CASCADE,
    CONSTRAINT fk_cs_supplier  FOREIGN KEY (supplier_id)  REFERENCES SUPPLIER(supplier_id)  ON DELETE CASCADE,
    CONSTRAINT chk_price_pos CHECK (unit_price > 0)
);

CREATE TABLE PROJECT (
    project_id    INT AUTO_INCREMENT PRIMARY KEY,
    name          VARCHAR(120) NOT NULL,
    team          VARCHAR(80),
    deadline_date DATE NOT NULL
);

-- What a project needs (its parts list). M:N between PROJECT and COMPONENT.
CREATE TABLE PROJECT_PART (
    project_id   INT NOT NULL,
    component_id INT NOT NULL,
    quantity     INT NOT NULL,
    PRIMARY KEY (project_id, component_id),
    CONSTRAINT fk_pp_project   FOREIGN KEY (project_id)   REFERENCES PROJECT(project_id) ON DELETE CASCADE,
    CONSTRAINT fk_pp_component FOREIGN KEY (component_id) REFERENCES COMPONENT(component_id),
    CONSTRAINT chk_pp_qty CHECK (quantity > 0)
);

CREATE TABLE PURCHASE_ORDER (
    po_id          INT AUTO_INCREMENT PRIMARY KEY,
    supplier_id    INT NOT NULL,
    order_date     DATE NOT NULL,
    promised_date  DATE NOT NULL,
    delivered_date DATE NULL,
    status         ENUM('OPEN','DELIVERED','CANCELLED') NOT NULL DEFAULT 'OPEN',
    CONSTRAINT fk_po_supplier FOREIGN KEY (supplier_id) REFERENCES SUPPLIER(supplier_id),
    CONSTRAINT chk_po_dates CHECK (promised_date >= order_date),
    CONSTRAINT chk_po_delivered CHECK (delivered_date IS NULL OR delivered_date >= order_date),
    CONSTRAINT chk_po_status_delivered CHECK ((status = 'DELIVERED') = (delivered_date IS NOT NULL))
);

CREATE TABLE PO_ITEM (
    po_id        INT NOT NULL,
    component_id INT NOT NULL,
    quantity     INT NOT NULL,
    PRIMARY KEY (po_id, component_id),
    CONSTRAINT fk_poi_po        FOREIGN KEY (po_id)        REFERENCES PURCHASE_ORDER(po_id) ON DELETE CASCADE,
    CONSTRAINT fk_poi_component FOREIGN KEY (component_id) REFERENCES COMPONENT(component_id),
    CONSTRAINT chk_poi_qty CHECK (quantity > 0)
);

CREATE TABLE LOCATION (
    location_id INT AUTO_INCREMENT PRIMARY KEY,
    name        VARCHAR(80) NOT NULL,
    CONSTRAINT uq_location_name UNIQUE (name)
);
-- location 1 is the default for movements that do not name one
INSERT INTO LOCATION(location_id, name) VALUES (1, 'Main Store');

-- Groups the OUT and IN movements of one transfer, as PURCHASE_ORDER groups a
-- delivery. Component, quantity, date and places live in STOCK_MOVEMENT only.
CREATE TABLE STOCK_TRANSFER (
    transfer_id INT AUTO_INCREMENT PRIMARY KEY,
    created_by  INT NOT NULL,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_st_user FOREIGN KEY (created_by) REFERENCES APP_USER(user_id)
);

CREATE TABLE STOCK_MOVEMENT (
    movement_id  INT AUTO_INCREMENT PRIMARY KEY,
    component_id INT NOT NULL,
    po_id        INT NULL,
    project_id   INT NULL,
    location_id  INT NOT NULL DEFAULT 1,
    transfer_id  INT NULL,
    reverses_id  INT NULL,                     -- set on the entry that undoes another one
    type         ENUM('IN','OUT') NOT NULL,
    qty          INT NOT NULL,
    moved_on     DATE NOT NULL,
    recorded_by  INT NOT NULL,
    status       ENUM('OK','REJECTED') NOT NULL DEFAULT 'OK',
    CONSTRAINT fk_sm_component FOREIGN KEY (component_id) REFERENCES COMPONENT(component_id),
    CONSTRAINT fk_sm_po        FOREIGN KEY (po_id)        REFERENCES PURCHASE_ORDER(po_id),
    CONSTRAINT fk_sm_project   FOREIGN KEY (project_id)   REFERENCES PROJECT(project_id),
    CONSTRAINT fk_sm_location  FOREIGN KEY (location_id)  REFERENCES LOCATION(location_id),
    CONSTRAINT fk_sm_transfer  FOREIGN KEY (transfer_id)  REFERENCES STOCK_TRANSFER(transfer_id),
    CONSTRAINT fk_sm_reverses  FOREIGN KEY (reverses_id)  REFERENCES STOCK_MOVEMENT(movement_id),
    CONSTRAINT uq_sm_reverses  UNIQUE (reverses_id),   -- an entry can be undone only once
    CONSTRAINT fk_sm_user      FOREIGN KEY (recorded_by)  REFERENCES APP_USER(user_id),
    CONSTRAINT chk_sm_qty CHECK (qty > 0),
    INDEX idx_sm_comp_date (component_id, moved_on)
);

CREATE TABLE FORECAST (
    component_id      INT NOT NULL,
    forecast_month    DATE NOT NULL,           -- first day of the month
    predicted_qty     DECIMAL(10,2) NOT NULL,
    is_seasonal_spike BOOLEAN NOT NULL DEFAULT FALSE,
    seasonal_factor   DECIMAL(4,2) NOT NULL DEFAULT 1.00,
    PRIMARY KEY (component_id, forecast_month),
    CONSTRAINT fk_fc_component FOREIGN KEY (component_id) REFERENCES COMPONENT(component_id) ON DELETE CASCADE
);

CREATE TABLE AUDIT_LOG (
    log_id     BIGINT AUTO_INCREMENT PRIMARY KEY,
    table_name VARCHAR(40) NOT NULL,
    row_id     VARCHAR(40) NOT NULL,
    action     VARCHAR(200) NOT NULL,
    changed_by INT NULL,
    changed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_audit_user FOREIGN KEY (changed_by) REFERENCES APP_USER(user_id)
);

-- ---------------------------------------------------------------------
-- VIEWS
-- ---------------------------------------------------------------------
CREATE VIEW v_current_stock AS
SELECT c.component_id, c.part_number, c.name, c.category, c.reorder_level,
       COALESCE(SUM(CASE WHEN m.status='OK' AND m.type='IN'  THEN m.qty END),0)
     - COALESCE(SUM(CASE WHEN m.status='OK' AND m.type='OUT' THEN m.qty END),0) AS on_hand
FROM COMPONENT c
LEFT JOIN STOCK_MOVEMENT m ON m.component_id = c.component_id
GROUP BY c.component_id, c.part_number, c.name, c.category, c.reorder_level;

CREATE VIEW v_location_stock AS
SELECT m.location_id, l.name AS location, m.component_id, c.part_number,
       COALESCE(SUM(CASE WHEN m.status='OK' AND m.type='IN'  THEN m.qty END),0)
     - COALESCE(SUM(CASE WHEN m.status='OK' AND m.type='OUT' THEN m.qty END),0) AS on_hand
FROM STOCK_MOVEMENT m
JOIN LOCATION  l ON l.location_id  = m.location_id
JOIN COMPONENT c ON c.component_id = m.component_id
GROUP BY m.location_id, l.name, m.component_id, c.part_number;

-- Real use of parts: issues that were accepted, are not transfers, and were not undone.
CREATE VIEW v_demand AS
SELECT m.movement_id, m.component_id, m.project_id, m.moved_on, m.qty
FROM STOCK_MOVEMENT m
LEFT JOIN STOCK_MOVEMENT u ON u.reverses_id = m.movement_id
WHERE m.type = 'OUT' AND m.status = 'OK' AND m.transfer_id IS NULL
  AND m.reverses_id IS NULL AND u.movement_id IS NULL;

-- Price used to estimate what stock and projects are worth: the lowest current supplier price.
CREATE VIEW v_component_price AS
SELECT component_id, MIN(unit_price) AS unit_price
FROM COMPONENT_SUPPLIER
GROUP BY component_id;

CREATE VIEW v_low_stock AS
SELECT * FROM v_current_stock WHERE on_hand <= reorder_level;

CREATE VIEW v_supplier_reliability AS
SELECT s.supplier_id, s.name,
       COUNT(po.po_id)                                   AS delivered_orders,
       ROUND(AVG(DATEDIFF(po.delivered_date, po.promised_date)),2) AS avg_delay_days,
       SUM(po.delivered_date <= po.promised_date)        AS on_time_orders
FROM SUPPLIER s
LEFT JOIN PURCHASE_ORDER po
       ON po.supplier_id = s.supplier_id AND po.delivered_date IS NOT NULL
GROUP BY s.supplier_id, s.name;

-- ---------------------------------------------------------------------
-- TRIGGERS
-- The app sets @app_user_id per connection so AFTER triggers know "who".
-- ---------------------------------------------------------------------
DELIMITER $$

-- 1. Integrity: an OUT larger than the stock AT ITS LOCATION is stored as REJECTED.
--    The component row is locked first, so two movements of the same part
--    run one after the other. The second one then counts the first (FOR SHARE
--    reads the latest committed rows, not an old snapshot).
CREATE TRIGGER trg_stock_before_insert
BEFORE INSERT ON STOCK_MOVEMENT
FOR EACH ROW
BEGIN
    DECLARE v_on_hand INT;
    DECLARE v_locked  INT;
    SELECT component_id INTO v_locked
      FROM COMPONENT WHERE component_id = NEW.component_id FOR UPDATE;
    IF NEW.type = 'OUT' THEN
        SELECT COALESCE(SUM(CASE WHEN type='IN' THEN qty ELSE -qty END),0)
          INTO v_on_hand
          FROM STOCK_MOVEMENT
         WHERE component_id = NEW.component_id
           AND location_id = NEW.location_id AND status = 'OK'
           FOR SHARE;
        IF NEW.qty > v_on_hand THEN
            SET NEW.status = 'REJECTED';
        END IF;
    END IF;
END$$

-- 2. Audit triggers
CREATE TRIGGER trg_stock_after_insert
AFTER INSERT ON STOCK_MOVEMENT
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('STOCK_MOVEMENT', NEW.movement_id,
            CONCAT('INSERT ',NEW.type,' qty=',NEW.qty,' comp=',NEW.component_id,' status=',NEW.status,
                   ' loc=',NEW.location_id, IF(NEW.transfer_id IS NULL, '', CONCAT(' transfer=',NEW.transfer_id)),
                   IF(NEW.reverses_id IS NULL, '', CONCAT(' undo=',NEW.reverses_id))),
            NEW.recorded_by);
END$$

CREATE TRIGGER trg_stock_after_update
AFTER UPDATE ON STOCK_MOVEMENT
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('STOCK_MOVEMENT', NEW.movement_id,
            CONCAT('UPDATE status ',OLD.status,'->',NEW.status,' qty ',OLD.qty,'->',NEW.qty),
            COALESCE(@app_user_id, NEW.recorded_by));
END$$

CREATE TRIGGER trg_component_after_insert
AFTER INSERT ON COMPONENT
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('COMPONENT', NEW.component_id, CONCAT('INSERT ',NEW.part_number), @app_user_id);
END$$

CREATE TRIGGER trg_component_after_update
AFTER UPDATE ON COMPONENT
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('COMPONENT', NEW.component_id,
            LEFT(CONCAT('UPDATE ',NEW.part_number,
                 ' reorder ',OLD.reorder_level,'->',NEW.reorder_level,
                 IF(OLD.category <> NEW.category, CONCAT(' category ',OLD.category,'->',NEW.category), ''),
                 IF(OLD.name <> NEW.name, CONCAT(' name ',OLD.name,'->',NEW.name), '')), 200),
            @app_user_id);
END$$

CREATE TRIGGER trg_po_after_insert
AFTER INSERT ON PURCHASE_ORDER
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('PURCHASE_ORDER', NEW.po_id, CONCAT('INSERT supplier=',NEW.supplier_id,' status=',NEW.status), @app_user_id);
END$$

CREATE TRIGGER trg_po_after_update
AFTER UPDATE ON PURCHASE_ORDER
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('PURCHASE_ORDER', NEW.po_id,
            CONCAT('UPDATE status ',OLD.status,'->',NEW.status,
                   ' delivered=',COALESCE(NEW.delivered_date,'NULL')),
            @app_user_id);
END$$

CREATE TRIGGER trg_supplier_after_insert
AFTER INSERT ON SUPPLIER
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('SUPPLIER', NEW.supplier_id, CONCAT('INSERT ',NEW.name), @app_user_id);
END$$

CREATE TRIGGER trg_location_after_insert
AFTER INSERT ON LOCATION
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('LOCATION', NEW.location_id, CONCAT('INSERT ',NEW.name), @app_user_id);
END$$

CREATE TRIGGER trg_price_after_insert
AFTER INSERT ON COMPONENT_SUPPLIER
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('COMPONENT_SUPPLIER', CONCAT(NEW.component_id,'/',NEW.supplier_id),
            CONCAT('INSERT comp=',NEW.component_id,' supplier=',NEW.supplier_id,' price=',NEW.unit_price),
            @app_user_id);
END$$

CREATE TRIGGER trg_price_after_update
AFTER UPDATE ON COMPONENT_SUPPLIER
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('COMPONENT_SUPPLIER', CONCAT(NEW.component_id,'/',NEW.supplier_id),
            CONCAT('UPDATE comp=',NEW.component_id,' supplier=',NEW.supplier_id,
                   ' price ',OLD.unit_price,'->',NEW.unit_price),
            @app_user_id);
END$$

CREATE TRIGGER trg_project_after_insert
AFTER INSERT ON PROJECT
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('PROJECT', NEW.project_id, CONCAT('INSERT ',NEW.name,' deadline=',NEW.deadline_date), @app_user_id);
END$$

CREATE TRIGGER trg_project_after_update
AFTER UPDATE ON PROJECT
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('PROJECT', NEW.project_id,
            CONCAT('UPDATE ',NEW.name,' deadline ',OLD.deadline_date,'->',NEW.deadline_date), @app_user_id);
END$$

CREATE TRIGGER trg_project_part_after_insert
AFTER INSERT ON PROJECT_PART
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('PROJECT_PART', CONCAT(NEW.project_id,'/',NEW.component_id),
            CONCAT('INSERT project=',NEW.project_id,' comp=',NEW.component_id,' qty=',NEW.quantity), @app_user_id);
END$$

CREATE TRIGGER trg_project_part_after_update
AFTER UPDATE ON PROJECT_PART
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('PROJECT_PART', CONCAT(NEW.project_id,'/',NEW.component_id),
            CONCAT('UPDATE project=',NEW.project_id,' comp=',NEW.component_id,' qty ',OLD.quantity,'->',NEW.quantity), @app_user_id);
END$$

CREATE TRIGGER trg_project_part_after_delete
AFTER DELETE ON PROJECT_PART
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('PROJECT_PART', CONCAT(OLD.project_id,'/',OLD.component_id),
            CONCAT('DELETE project=',OLD.project_id,' comp=',OLD.component_id,' qty=',OLD.quantity), @app_user_id);
END$$

CREATE TRIGGER trg_user_after_insert
AFTER INSERT ON APP_USER
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('APP_USER', NEW.user_id, CONCAT('INSERT ',NEW.username,' role=',NEW.role), @app_user_id);
END$$

-- login lockout / unlock events (password_hash is never written to the log)
CREATE TRIGGER trg_user_after_update
AFTER UPDATE ON APP_USER
FOR EACH ROW
BEGIN
    IF NOT (OLD.locked_until <=> NEW.locked_until) THEN
        INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
        VALUES ('APP_USER', NEW.user_id,
                IF(NEW.locked_until IS NULL, CONCAT('UNLOCK ',NEW.username),
                   CONCAT('LOCKED ',NEW.username,' until ',NEW.locked_until,' after ',NEW.failed_logins,' failed logins')),
                @app_user_id);
    END IF;
END$$

-- ---------------------------------------------------------------------
-- STORED PROCEDURE: 3-month moving average + deadline seasonality
--   * Forecasts the month after the latest month with movements.
--   * Averages COMPLETE months only: the current month is still being used up,
--     so counting it would make the forecast too low.
--   * Transfers and undone issues are not demand (see v_demand).
--   * A month is seasonal if a project deadline falls in it, or up to 14 days
--     after it ends. (Usage drops once a deadline has passed.)
--   * The seasonal factor is learned: the median of actual / moving average over
--     past seasonal months, for all components. 1.30 until 2 such months exist.
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_forecast_component(IN p_component_id INT)
BEGIN
    DECLARE v_first_month  DATE;
    DECLARE v_last_month   DATE;
    DECLARE v_target_month DATE;
    DECLARE v_avg          DECIMAL(10,2);
    DECLARE v_spike        BOOLEAN DEFAULT FALSE;
    DECLARE v_past_months  INT DEFAULT 0;
    DECLARE v_median       DECIMAL(12,4);
    DECLARE v_factor       DECIMAL(4,2) DEFAULT 1.00;

    SELECT DATE_FORMAT(MIN(moved_on), '%Y-%m-01'),
           DATE_ADD(DATE_FORMAT(MAX(moved_on), '%Y-%m-01'), INTERVAL 1 MONTH)
      INTO v_first_month, v_target_month FROM STOCK_MOVEMENT;
    IF v_target_month IS NULL THEN
        SET v_target_month = DATE_ADD(DATE_FORMAT(CURDATE(), '%Y-%m-01'), INTERVAL 1 MONTH);
    END IF;

    -- optional override: SET @forecast_month = '2026-07-01' before CALL to forecast/backtest any month
    IF @forecast_month IS NOT NULL THEN
        SET v_target_month = DATE_FORMAT(@forecast_month, '%Y-%m-01');
    END IF;

    -- last month to average: the one before the target, or last calendar month if that is still running
    SET v_last_month = LEAST(DATE_SUB(v_target_month, INTERVAL 1 MONTH),
                             DATE_SUB(DATE_FORMAT(CURDATE(), '%Y-%m-01'), INTERVAL 1 MONTH));

    -- missing months count as 0
    SELECT COALESCE(SUM(qty),0) / 3 INTO v_avg
      FROM v_demand
     WHERE component_id = p_component_id
       AND moved_on >= DATE_SUB(v_last_month, INTERVAL 2 MONTH)
       AND moved_on <  DATE_ADD(v_last_month, INTERVAL 1 MONTH);

    IF EXISTS (SELECT 1 FROM PROJECT
                WHERE deadline_date BETWEEN v_target_month
                                        AND DATE_ADD(LAST_DAY(v_target_month), INTERVAL 14 DAY)) THEN
        SET v_spike = TRUE;

        WITH RECURSIVE months AS (
            SELECT v_first_month AS m
            UNION ALL
            SELECT DATE_ADD(m, INTERVAL 1 MONTH) FROM months WHERE m < v_last_month
        ), used AS (
            SELECT component_id, CAST(DATE_FORMAT(moved_on, '%Y-%m-01') AS DATE) AS m, SUM(qty) AS q
              FROM v_demand
             GROUP BY component_id, CAST(DATE_FORMAT(moved_on, '%Y-%m-01') AS DATE)
        ), based AS (
            SELECT c.component_id, months.m, COALESCE(used.q, 0) AS q,
                   AVG(COALESCE(used.q, 0)) OVER w AS base, COUNT(*) OVER w AS n_before
              FROM COMPONENT c CROSS JOIN months
              LEFT JOIN used ON used.component_id = c.component_id AND used.m = months.m
            WINDOW w AS (PARTITION BY c.component_id ORDER BY months.m ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING)
        ), ratios AS (
            SELECT b.m, b.q / b.base AS r
              FROM based b
             WHERE b.n_before = 3 AND b.base > 0
               AND EXISTS (SELECT 1 FROM PROJECT p
                            WHERE p.deadline_date BETWEEN b.m AND DATE_ADD(LAST_DAY(b.m), INTERVAL 14 DAY))
        ), ranked AS (
            SELECT r, ROW_NUMBER() OVER (ORDER BY r) AS pos, COUNT(*) OVER () AS n FROM ratios
        )
        SELECT (SELECT COUNT(DISTINCT m) FROM ratios),
               (SELECT AVG(r) FROM ranked WHERE pos IN (FLOOR((n + 1) / 2), CEIL((n + 1) / 2)))
          INTO v_past_months, v_median;

        SET v_factor = IF(v_past_months >= 2, LEAST(3.00, GREATEST(1.00, v_median)), 1.30);
        SET v_avg = v_avg * v_factor;
    END IF;

    INSERT INTO FORECAST(component_id, forecast_month, predicted_qty, is_seasonal_spike, seasonal_factor)
    VALUES (p_component_id, v_target_month, v_avg, v_spike, v_factor)
    ON DUPLICATE KEY UPDATE predicted_qty = VALUES(predicted_qty),
                            is_seasonal_spike = VALUES(is_seasonal_spike),
                            seasonal_factor = VALUES(seasonal_factor);

    SELECT p_component_id AS component_id, v_target_month AS forecast_month,
           v_avg AS predicted_qty, v_spike AS is_seasonal_spike, v_factor AS seasonal_factor;
END$$

DELIMITER ;
