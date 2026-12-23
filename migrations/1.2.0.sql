-- Upgrades a v1.1.0 database to v1.2.0 WITHOUT losing data.
-- Run once as the schema owner:  mysql -uinv -p -h127.0.0.1 < migrations/1.2.0.sql
-- Existing stock is placed in a location called 'Main Store'.
-- New installs do not need this: schema.sql and security.sql already include it.
USE inventory_db;

CREATE TABLE LOCATION (
    location_id INT AUTO_INCREMENT PRIMARY KEY,
    name        VARCHAR(80) NOT NULL,
    CONSTRAINT uq_location_name UNIQUE (name)
);
INSERT INTO LOCATION(location_id, name) VALUES (1, 'Main Store');

CREATE TABLE STOCK_TRANSFER (
    transfer_id INT AUTO_INCREMENT PRIMARY KEY,
    created_by  INT NOT NULL,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_st_user FOREIGN KEY (created_by) REFERENCES APP_USER(user_id)
);

ALTER TABLE STOCK_MOVEMENT
    ADD COLUMN location_id INT NOT NULL DEFAULT 1 AFTER project_id,
    ADD COLUMN transfer_id INT NULL AFTER location_id,
    ADD CONSTRAINT fk_sm_location FOREIGN KEY (location_id) REFERENCES LOCATION(location_id),
    ADD CONSTRAINT fk_sm_transfer FOREIGN KEY (transfer_id) REFERENCES STOCK_TRANSFER(transfer_id);
ALTER TABLE FORECAST
    ADD COLUMN seasonal_factor DECIMAL(4,2) NOT NULL DEFAULT 1.00 AFTER is_seasonal_spike;
UPDATE FORECAST SET seasonal_factor = 1.30 WHERE is_seasonal_spike;

CREATE VIEW v_location_stock AS
SELECT m.location_id, l.name AS location, m.component_id, c.part_number,
       COALESCE(SUM(CASE WHEN m.status='OK' AND m.type='IN'  THEN m.qty END),0)
     - COALESCE(SUM(CASE WHEN m.status='OK' AND m.type='OUT' THEN m.qty END),0) AS on_hand
FROM STOCK_MOVEMENT m
JOIN LOCATION  l ON l.location_id  = m.location_id
JOIN COMPONENT c ON c.component_id = m.component_id
GROUP BY m.location_id, l.name, m.component_id, c.part_number;

DROP TRIGGER IF EXISTS trg_stock_before_insert;
DROP TRIGGER IF EXISTS trg_stock_after_insert;
DROP TRIGGER IF EXISTS trg_location_after_insert;
DROP PROCEDURE IF EXISTS sp_forecast_component;

DELIMITER $$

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

CREATE TRIGGER trg_stock_after_insert
AFTER INSERT ON STOCK_MOVEMENT
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('STOCK_MOVEMENT', NEW.movement_id,
            CONCAT('INSERT ',NEW.type,' qty=',NEW.qty,' comp=',NEW.component_id,' status=',NEW.status,
                   ' loc=',NEW.location_id, IF(NEW.transfer_id IS NULL, '', CONCAT(' transfer=',NEW.transfer_id))),
            NEW.recorded_by);
END$$

CREATE TRIGGER trg_location_after_insert
AFTER INSERT ON LOCATION
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('LOCATION', NEW.location_id, CONCAT('INSERT ',NEW.name), @app_user_id);
END$$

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
      FROM STOCK_MOVEMENT
     WHERE component_id = p_component_id
       AND type = 'OUT' AND status = 'OK' AND transfer_id IS NULL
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
              FROM STOCK_MOVEMENT
             WHERE type = 'OUT' AND status = 'OK' AND transfer_id IS NULL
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

-- storage locations and transfers between them
GRANT INSERT ON inventory_db.LOCATION           TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT INSERT ON inventory_db.STOCK_TRANSFER     TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT EXECUTE ON PROCEDURE inventory_db.sp_forecast_component TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT SELECT ON inventory_db.v_location_stock       TO 'elec_report'@'localhost', 'elec_report'@'127.0.0.1';
