-- Upgrades a v1.2.0 database to v1.3.0 WITHOUT losing data.
-- Run once as the schema owner:  mysql -uinv -p -h127.0.0.1 < migrations/1.3.0.sql
-- New installs do not need this: schema.sql and security.sql already include it.
USE inventory_db;

CREATE TABLE PROJECT_PART (
    project_id   INT NOT NULL,
    component_id INT NOT NULL,
    quantity     INT NOT NULL,
    PRIMARY KEY (project_id, component_id),
    CONSTRAINT fk_pp_project   FOREIGN KEY (project_id)   REFERENCES PROJECT(project_id) ON DELETE CASCADE,
    CONSTRAINT fk_pp_component FOREIGN KEY (component_id) REFERENCES COMPONENT(component_id),
    CONSTRAINT chk_pp_qty CHECK (quantity > 0)
);

ALTER TABLE STOCK_MOVEMENT
    ADD COLUMN reverses_id INT NULL AFTER transfer_id,
    ADD CONSTRAINT fk_sm_reverses FOREIGN KEY (reverses_id) REFERENCES STOCK_MOVEMENT(movement_id),
    ADD CONSTRAINT uq_sm_reverses UNIQUE (reverses_id);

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

DROP TRIGGER IF EXISTS trg_stock_after_insert;
DROP TRIGGER IF EXISTS trg_project_part_after_insert;
DROP TRIGGER IF EXISTS trg_project_part_after_update;
DROP TRIGGER IF EXISTS trg_project_part_after_delete;
DROP PROCEDURE IF EXISTS sp_forecast_component;

DELIMITER $$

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

-- project parts lists. The only DELETE the app has: a plan can change, the stock history cannot
GRANT INSERT, DELETE ON inventory_db.PROJECT_PART TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT UPDATE (quantity) ON inventory_db.PROJECT_PART TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT EXECUTE ON PROCEDURE inventory_db.sp_forecast_component TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
