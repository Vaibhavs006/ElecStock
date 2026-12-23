-- Upgrades a v1.0.0 database to v1.1.0 WITHOUT losing data.
-- Run once as the schema owner:  mysql -uinv -p -h127.0.0.1 < migrations/1.1.0.sql
-- New installs do not need this: schema.sql and security.sql already include it.
USE inventory_db;

DROP TRIGGER IF EXISTS trg_stock_before_insert;
DROP TRIGGER IF EXISTS trg_component_after_update;
DROP TRIGGER IF EXISTS trg_supplier_after_insert;
DROP TRIGGER IF EXISTS trg_price_after_insert;
DROP TRIGGER IF EXISTS trg_price_after_update;
DROP TRIGGER IF EXISTS trg_project_after_insert;
DROP TRIGGER IF EXISTS trg_project_after_update;
DROP TRIGGER IF EXISTS trg_user_after_insert;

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
         WHERE component_id = NEW.component_id AND status = 'OK'
           FOR SHARE;
        IF NEW.qty > v_on_hand THEN
            SET NEW.status = 'REJECTED';
        END IF;
    END IF;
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

CREATE TRIGGER trg_supplier_after_insert
AFTER INSERT ON SUPPLIER
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('SUPPLIER', NEW.supplier_id, CONCAT('INSERT ',NEW.name), @app_user_id);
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

CREATE TRIGGER trg_user_after_insert
AFTER INSERT ON APP_USER
FOR EACH ROW
BEGIN
    INSERT INTO AUDIT_LOG(table_name,row_id,action,changed_by)
    VALUES ('APP_USER', NEW.user_id, CONCAT('INSERT ',NEW.username,' role=',NEW.role), @app_user_id);
END$$

DELIMITER ;

-- admin screens: users, projects, supplier prices, component details
GRANT INSERT ON inventory_db.APP_USER           TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT INSERT ON inventory_db.PROJECT            TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT INSERT ON inventory_db.COMPONENT_SUPPLIER TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT UPDATE (name, team, deadline_date)       ON inventory_db.PROJECT            TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT UPDATE (unit_price)                      ON inventory_db.COMPONENT_SUPPLIER TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
GRANT UPDATE (name, category, reorder_level)   ON inventory_db.COMPONENT          TO 'elec_web'@'localhost', 'elec_web'@'127.0.0.1';
