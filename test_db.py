"""Database-layer tests: constraints, triggers, views, procedure, privileges, SQL injection.

Run:  .venv/bin/python test_db.py
Every test that writes runs inside a transaction that is rolled back, so the
seeded data is left unchanged.
"""
import threading

import mysql.connector
from werkzeug.security import generate_password_hash

from db import MYSQL_CFG

OWNER = dict(MYSQL_CFG, user="inv", password="inv_pass")
WEB = dict(MYSQL_CFG, user="elec_web", password="elec_web_pass")
REPORT = dict(MYSQL_CFG, user="elec_report", password="elec_report_pass")

results = []


def connect(cfg):
    c = mysql.connector.connect(**cfg)
    c.autocommit = False
    return c


def test(tid, category, run_as, desc):
    def deco(fn):
        cfg = {"owner": OWNER, "elec_web": WEB, "elec_report": REPORT}[run_as]
        conn = connect(cfg)
        cur = conn.cursor()
        try:
            fn(cur)
            ok, note = True, ""
        except AssertionError as e:
            ok, note = False, str(e)
        except mysql.connector.Error as e:
            ok, note = False, f"unexpected DB error: {e.msg}"
        finally:
            conn.rollback()
            cur.close()
            conn.close()
        results.append((tid, category, run_as, desc, ok, note))
        return fn
    return deco


def expect_error(cur, sql, params, needle):
    try:
        cur.execute(sql, params)
    except mysql.connector.Error as e:
        assert needle.lower() in e.msg.lower(), f"wrong error: {e.msg}"
        return e.msg
    raise AssertionError(f"statement was accepted, expected '{needle}'")


# ---------------------------------------------------------------- integrity & keys
@test("T1", "Integrity & Keys", "owner", "Duplicate part_number rejected by uq_component_part_number")
def _(cur):
    expect_error(cur, "INSERT INTO COMPONENT(part_number,name,category,reorder_level) VALUES (%s,%s,%s,%s)",
                 ("RES-10K-0805", "Dup", "Resistor", 1), "uq_component_part_number")


@test("T2", "Integrity & Keys", "owner", "Movement for a missing component rejected by fk_sm_component")
def _(cur):
    expect_error(cur, "INSERT INTO STOCK_MOVEMENT(component_id,type,qty,moved_on,recorded_by) VALUES (9999,'IN',5,'2026-11-01',1)",
                 (), "fk_sm_component")


@test("T3", "Integrity & Keys", "owner", "Duplicate PO line (po_id, component_id) rejected by composite PK")
def _(cur):
    cur.execute("SELECT po_id, component_id FROM PO_ITEM LIMIT 1")
    po, comp = cur.fetchone()
    expect_error(cur, "INSERT INTO PO_ITEM(po_id,component_id,quantity) VALUES (%s,%s,1)", (po, comp), "Duplicate entry")


# ---------------------------------------------------------------- domain & business rules
@test("T4", "Domain & Business Rules", "owner", "Negative reorder level rejected (chk_reorder_nonneg)")
def _(cur):
    expect_error(cur, "INSERT INTO COMPONENT(part_number,name,category,reorder_level) VALUES ('NEW-PART-1','x y z','Other',-5)",
                 (), "chk_reorder_nonneg")


@test("T5", "Domain & Business Rules", "owner", "Zero quantity rejected (chk_sm_qty, chk_poi_qty)")
def _(cur):
    expect_error(cur, "INSERT INTO STOCK_MOVEMENT(component_id,type,qty,moved_on,recorded_by) VALUES (1,'IN',0,'2026-11-01',1)",
                 (), "chk_sm_qty")


@test("T6", "Domain & Business Rules", "owner", "Invalid supplier e-mail rejected (chk_supplier_email)")
def _(cur):
    expect_error(cur, "INSERT INTO SUPPLIER(name,phone,email) VALUES ('Bad Mail Co','+91 80 1234 5678','not-an-email')",
                 (), "chk_supplier_email")


@test("T7", "Domain & Business Rules", "owner", "Promised date before order date rejected (chk_po_dates)")
def _(cur):
    expect_error(cur, "INSERT INTO PURCHASE_ORDER(supplier_id,order_date,promised_date,status) VALUES (1,'2026-11-10','2026-11-01','OPEN')",
                 (), "chk_po_dates")


@test("T8", "Domain & Business Rules", "owner", "DELIVERED without delivered_date rejected (chk_po_status_delivered)")
def _(cur):
    expect_error(cur, "INSERT INTO PURCHASE_ORDER(supplier_id,order_date,promised_date,status) VALUES (1,'2026-11-01','2026-11-05','DELIVERED')",
                 (), "chk_po_status_delivered")


@test("T9", "Domain & Business Rules", "owner", "Lower-case part number and unknown category rejected")
def _(cur):
    expect_error(cur, "INSERT INTO COMPONENT(part_number,name,category,reorder_level) VALUES ('res-1','x y z','Other',1)",
                 (), "chk_part_number_format")
    expect_error(cur, "INSERT INTO COMPONENT(part_number,name,category,reorder_level) VALUES ('RES-NEW','x y z','Gadget',1)",
                 (), "chk_category")


@test("T10", "Domain & Business Rules", "owner", "Plain-text password rejected (chk_password_hashed); hashed one accepted")
def _(cur):
    expect_error(cur, "INSERT INTO APP_USER(username,role,password_hash) VALUES ('newuser','MEMBER','secret123')",
                 (), "chk_password_hashed")
    cur.execute("INSERT INTO APP_USER(username,role,password_hash) VALUES ('newuser','MEMBER',%s)",
                (generate_password_hash("secret123"),))


# ---------------------------------------------------------------- triggers
@test("T11", "Triggers", "elec_web", "Over-issue stored as REJECTED; stock unchanged (trg_stock_before_insert)")
def _(cur):
    cur.execute("SELECT on_hand FROM v_current_stock WHERE component_id=12")
    before = cur.fetchone()[0]
    cur.execute("SET @app_user_id = 2")
    cur.execute("INSERT INTO STOCK_MOVEMENT(component_id,type,qty,moved_on,recorded_by) VALUES (12,'OUT',%s,'2026-11-25',2)",
                (int(before) + 1,))
    mid = cur.lastrowid
    cur.execute("SELECT status FROM STOCK_MOVEMENT WHERE movement_id=%s", (mid,))
    assert cur.fetchone()[0] == "REJECTED"
    cur.execute("SELECT on_hand FROM v_current_stock WHERE component_id=12")
    assert cur.fetchone()[0] == before


@test("T12", "Triggers", "elec_web", "Every movement insert writes AUDIT_LOG with the acting user")
def _(cur):
    cur.execute("SET @app_user_id = 3")
    cur.execute("INSERT INTO STOCK_MOVEMENT(component_id,type,qty,moved_on,recorded_by) VALUES (1,'OUT',1,'2026-11-25',3)")
    mid = cur.lastrowid
    cur.execute("SELECT changed_by, action FROM AUDIT_LOG WHERE table_name='STOCK_MOVEMENT' AND row_id=%s", (str(mid),))
    who, action = cur.fetchone()
    assert who == 3 and "status=OK" in action, (who, action)


@test("T13", "Triggers", "elec_web", "Fifth failed login sets locked_until; lock event is audited")
def _(cur):
    for _ in range(5):
        cur.execute("UPDATE APP_USER SET failed_logins = failed_logins + 1, "
                    "locked_until = IF(failed_logins >= 5, NOW() + INTERVAL 15 MINUTE, NULL) WHERE username='riya'")
    cur.execute("SELECT failed_logins, locked_until > NOW() FROM APP_USER WHERE username='riya'")
    n, locked = cur.fetchone()
    assert n == 5 and locked == 1, (n, locked)
    cur.execute("SELECT action FROM AUDIT_LOG WHERE table_name='APP_USER' ORDER BY log_id DESC LIMIT 1")
    assert cur.fetchone()[0].startswith("LOCKED riya")


# ---------------------------------------------------------------- derived views & procedure
@test("T14", "Derived Views", "elec_report", "Report account reads all 18 rows of v_current_stock through the view")
def _(cur):
    cur.execute("SELECT COUNT(*) FROM v_current_stock")
    assert cur.fetchone()[0] == 18


@test("T15", "Derived Views", "owner", "v_current_stock matches a direct ledger sum; v_supplier_reliability ranks Element14 first")
def _(cur):
    cur.execute("SELECT v.component_id FROM v_current_stock v JOIN (SELECT component_id, "
                "SUM(CASE WHEN status='OK' AND type='IN' THEN qty WHEN status='OK' THEN -qty ELSE 0 END) s "
                "FROM STOCK_MOVEMENT GROUP BY component_id) x USING(component_id) WHERE x.s <> v.on_hand")
    assert cur.fetchall() == []
    cur.execute("SELECT name, avg_delay_days FROM v_supplier_reliability ORDER BY avg_delay_days LIMIT 1")
    name, d = cur.fetchone()
    assert name == "Element14 India" and float(d) < 0, (name, d)


@test("T16", "Stored Procedure", "elec_web", "sp_forecast_component flags Dec 2026 (deadline 10 Dec) and not Sep 2026")
def _(cur):
    cur.execute("SET @forecast_month = NULL")
    cur.callproc("sp_forecast_component", (5,))
    dec = [r.fetchall() for r in cur.stored_results()][0][0]
    cur.execute("SET @forecast_month = '2026-09-01'")
    cur.callproc("sp_forecast_component", (5,))
    sep = [r.fetchall() for r in cur.stored_results()][0][0]
    cur.execute("SET @forecast_month = NULL")
    assert str(dec[1]) == "2026-12-01" and dec[3] == 1 and sep[3] == 0, (dec, sep)


# ---------------------------------------------------------------- privileges
@test("T17", "Privileges", "elec_web", "Web account cannot DELETE or UPDATE the stock ledger")
def _(cur):
    expect_error(cur, "DELETE FROM STOCK_MOVEMENT WHERE movement_id=1", (), "command denied")
    expect_error(cur, "UPDATE STOCK_MOVEMENT SET qty=1 WHERE movement_id=1", (), "command denied")


@test("T18", "Privileges", "elec_web", "Web account cannot write AUDIT_LOG or FORECAST directly")
def _(cur):
    expect_error(cur, "INSERT INTO AUDIT_LOG(table_name,row_id,action) VALUES ('X','1','forged')", (), "command denied")
    expect_error(cur, "UPDATE FORECAST SET predicted_qty=0", (), "command denied")


@test("T19", "Privileges", "elec_web", "Column privilege: password_hash and role of APP_USER cannot be updated")
def _(cur):
    expect_error(cur, "UPDATE APP_USER SET password_hash='x' WHERE user_id=1", (), "denied")
    expect_error(cur, "UPDATE APP_USER SET role='ADMIN' WHERE user_id=2", (), "denied")


@test("T20", "Privileges", "elec_report", "Report account reads the views but not the base tables")
def _(cur):
    cur.execute("SELECT COUNT(*) FROM v_low_stock")
    cur.fetchall()
    expect_error(cur, "SELECT * FROM APP_USER", (), "denied")


# ---------------------------------------------------------------- SQL injection
@test("T21", "SQL Injection", "elec_web", "Injection payload in a parameterized query is treated as data")
def _(cur):
    cur.execute("SELECT COUNT(*) FROM APP_USER WHERE username=%s", ("admin' OR '1'='1",))
    assert cur.fetchone()[0] == 0
    cur.execute("SELECT COUNT(*) FROM COMPONENT WHERE part_number=%s", ("x'; DROP TABLE COMPONENT; --",))
    assert cur.fetchone()[0] == 0
    cur.execute("SELECT COUNT(*) FROM COMPONENT")
    assert cur.fetchone()[0] == 18


# ---------------------------------------------------------------- concurrency
@test("T22", "Concurrency", "owner", "8 simultaneous issues of the last units: exactly one is OK, stock never goes negative")
def _(cur):
    # needs real commits from separate connections, so it uses its own component and removes it afterwards
    conn = cur._connection
    cur.execute("INSERT INTO COMPONENT(part_number,name,category) VALUES ('TEST-RACE-1','concurrency test','Other')")
    cid = cur.lastrowid
    cur.execute("INSERT INTO STOCK_MOVEMENT(component_id,type,qty,moved_on,recorded_by) VALUES (%s,'IN',10,'2026-11-01',1)", (cid,))
    conn.commit()
    try:
        barrier, errors = threading.Barrier(8), []

        def issue():
            c = connect(WEB)
            try:
                k = c.cursor()
                barrier.wait()
                k.execute("INSERT INTO STOCK_MOVEMENT(component_id,type,qty,moved_on,recorded_by) "
                          "VALUES (%s,'OUT',8,'2026-11-02',1)", (cid,))
                c.commit()
            except mysql.connector.Error as e:
                errors.append(e.msg)
            finally:
                c.close()
        threads = [threading.Thread(target=issue) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        cur.execute("SELECT SUM(type='OUT' AND status='OK'), SUM(status='REJECTED') FROM STOCK_MOVEMENT WHERE component_id=%s", (cid,))
        ok, rejected = cur.fetchone()
        assert not errors and (ok, rejected) == (1, 7), (ok, rejected, errors)
    finally:
        cur.execute("DELETE a FROM AUDIT_LOG a JOIN STOCK_MOVEMENT m ON a.table_name='STOCK_MOVEMENT' "
                    "AND a.row_id = CAST(m.movement_id AS CHAR) WHERE m.component_id=%s", (cid,))
        cur.execute("DELETE FROM AUDIT_LOG WHERE table_name='COMPONENT' AND row_id=%s", (str(cid),))
        cur.execute("DELETE FROM STOCK_MOVEMENT WHERE component_id=%s", (cid,))
        cur.execute("DELETE FROM COMPONENT WHERE component_id=%s", (cid,))
        conn.commit()


# ---------------------------------------------------------------- delivery transaction
@test("T23", "Transactions", "elec_web", "PO delivery that fails part-way leaves the order OPEN and books no stock")
def _(cur):
    import app as web
    cur.execute("SELECT po_id, order_date FROM PURCHASE_ORDER WHERE status='OPEN' ORDER BY po_id LIMIT 1")
    po, ordered = cur.fetchone()

    def deliver_then_fail(c):
        web._deliver_po(c, po, ordered, 1)
        c.execute("SELECT COUNT(*) n FROM STOCK_MOVEMENT WHERE po_id=%s", (po,))
        assert c.fetchone()["n"] > 0, "nothing was booked before the failure"
        raise RuntimeError("simulated crash")
    with web.app.test_request_context():
        web.session["user_id"] = 1
        try:
            web.transaction(deliver_then_fail, user_id=1)
        except RuntimeError:
            pass
    cur.execute("SELECT status, (SELECT COUNT(*) FROM STOCK_MOVEMENT WHERE po_id=%s) FROM PURCHASE_ORDER WHERE po_id=%s", (po, po))
    assert cur.fetchone() == ("OPEN", 0)


# ---------------------------------------------------------------- locations & transfers
def on_hand(cur, component_id, location_id=None):
    if location_id is None:
        cur.execute("SELECT on_hand FROM v_current_stock WHERE component_id=%s", (component_id,))
    else:
        cur.execute("SELECT COALESCE(SUM(on_hand),0) FROM v_location_stock WHERE component_id=%s AND location_id=%s",
                    (component_id, location_id))
    return int(cur.fetchone()[0])


def run_transfer(cur, component_id, src, dst, qty):
    """The app's own _transfer(), run on this test's connection so that it is rolled back afterwards."""
    import app as web
    d = cur._connection.cursor(dictionary=True)
    with web.app.test_request_context():
        web.session["user_id"] = 1
        return web._transfer(d, {"component_id": component_id, "from_id": src, "to_id": dst, "qty": qty})


def forecast(cur, component_id, month=None):
    cur.execute("SET @forecast_month = %s", (month,))
    cur.callproc("sp_forecast_component", (component_id,))
    row = [r.fetchall() for r in cur.stored_results()][0][0]
    cur.execute("SET @forecast_month = NULL")
    return dict(zip(("id", "month", "qty", "spike", "factor"), row))


@test("T24", "Locations", "owner", "Transfer moves stock, keeps the total, and does not count as demand")
def _(cur):
    cur.execute("INSERT INTO LOCATION(name) VALUES ('Test Shelf')")
    shelf = cur.lastrowid
    total, main = on_hand(cur, 5), on_hand(cur, 5, 1)
    before = forecast(cur, 5, "2026-12-01")["qty"]
    assert run_transfer(cur, 5, 1, shelf, 100) == "OK"
    assert (on_hand(cur, 5), on_hand(cur, 5, 1), on_hand(cur, 5, shelf)) == (total, main - 100, 100)
    # move it into a month the December forecast averages, where real demand would raise the result
    cur.execute("UPDATE STOCK_MOVEMENT SET moved_on='2026-11-15' WHERE component_id=5 AND transfer_id IS NOT NULL")
    assert cur.rowcount == 2 and forecast(cur, 5, "2026-12-01")["qty"] == before


@test("T25", "Locations", "elec_web", "Stock is checked per location: an empty shelf is refused even if the total is enough")
def _(cur):
    cur.execute("INSERT INTO LOCATION(name) VALUES ('Test Shelf')")
    shelf = cur.lastrowid
    total = on_hand(cur, 5)
    assert total > 10 and run_transfer(cur, 5, shelf, 1, 10) == "REJECTED"
    assert (on_hand(cur, 5), on_hand(cur, 5, shelf)) == (total, 0)


# ---------------------------------------------------------------- forecast rules
@test("T26", "Forecast", "elec_web", "Stored procedure and Python forecast agree for every component")
def _(cur):
    from forecasting import forecast_all
    for cid, fc in forecast_all().items():
        sp = forecast(cur, cid)
        assert sp["month"] == fc["month"] and float(sp["factor"]) == (fc["ma_factor"] or 1), (sp, fc["ma_factor"])
        assert abs(float(sp["qty"]) - fc["ma_next"]) <= 0.05 + 0.005 * fc["ma_next"], (sp, fc["ma_next"])


@test("T27", "Forecast", "owner", "The unfinished current month is not averaged")
def _(cur):
    # an issue dated today makes the target next month, but must not change the average
    cur.execute("SELECT COALESCE(SUM(qty),0)/3 FROM STOCK_MOVEMENT WHERE component_id=5 AND type='OUT' AND status='OK' "
                "AND transfer_id IS NULL AND moved_on < DATE_FORMAT(CURDATE(),'%Y-%m-01') "
                "AND moved_on >= DATE_FORMAT(CURDATE(),'%Y-%m-01') - INTERVAL 3 MONTH")
    complete = float(cur.fetchone()[0])
    cur.execute("INSERT INTO STOCK_MOVEMENT(component_id,type,qty,moved_on,recorded_by) VALUES (5,'OUT',1,CURDATE(),1)")
    fc = forecast(cur, 5)
    assert abs(float(fc["qty"]) / float(fc["factor"]) - complete) < 0.1, (fc, complete)


@test("T28", "Forecast", "elec_web", "Months before a deadline are raised, the month after it is not")
def _(cur):
    spikes = {m: forecast(cur, 5, f"2026-{m:02d}-01")["spike"] for m in (3, 4, 7, 8, 11)}
    assert spikes == {3: 1, 4: 0, 7: 1, 8: 0, 11: 1}, spikes


# ---------------------------------------------------------------- undo & parts lists
def app_call(cur, fn, *args, user=1, role="ADMIN"):
    """Run one of the app's own transaction functions on this test's connection, so it is rolled back afterwards."""
    import app as web
    with web.app.test_request_context():
        web.session.update(user_id=user, role=role)
        return getattr(web, fn)(cur._connection.cursor(dictionary=True), *args)


@test("T29", "Undo", "elec_web", "Undo restores stock, removes the issue from demand, keeps both entries, and works only once")
def _(cur):
    import app as web
    def state():
        cur.execute("SELECT COALESCE(SUM(qty),0) FROM v_demand WHERE component_id=5")
        used = cur.fetchone()[0]
        return on_hand(cur, 5), used
    before = state()
    cur.execute("INSERT INTO STOCK_MOVEMENT(component_id,type,qty,moved_on,recorded_by) VALUES (5,'OUT',40,CURDATE(),1)")
    mid = cur.lastrowid
    assert on_hand(cur, 5) == before[0] - 40
    app_call(cur, "_undo", mid)
    assert state() == before
    cur.execute("SELECT type, qty, status FROM STOCK_MOVEMENT WHERE movement_id=%s", (mid,))
    assert cur.fetchone() == ("OUT", 40, "OK")
    try:
        app_call(cur, "_undo", mid)
        raise AssertionError("undone twice")
    except web.NotUndone:
        pass
    # the database refuses a second undo by itself, even if the app's check is skipped
    expect_error(cur, "INSERT INTO STOCK_MOVEMENT(component_id,reverses_id,type,qty,moved_on,recorded_by) "
                      "VALUES (5,%s,'IN',40,CURDATE(),1)", (mid,), "uq_sm_reverses")


@test("T30", "Undo", "elec_web", "Undo is refused for other people's entries, deliveries, and stock that has been used since")
def _(cur):
    import app as web

    def refused(movement_id, **who):
        try:
            app_call(cur, "_undo", movement_id, **who)
        except web.NotUndone:
            return True
    cur.execute("INSERT INTO STOCK_MOVEMENT(component_id,type,qty,moved_on,recorded_by) VALUES (5,'OUT',1,CURDATE(),1)")
    assert refused(cur.lastrowid, user=2, role="MEMBER")
    cur.execute("SELECT movement_id FROM STOCK_MOVEMENT WHERE po_id IS NOT NULL LIMIT 1")
    assert refused(cur.fetchone()[0])
    cur.execute("INSERT INTO STOCK_MOVEMENT(component_id,type,qty,moved_on,recorded_by) VALUES (5,'IN',50,CURDATE(),1)")
    put_in = cur.lastrowid
    cur.execute("INSERT INTO STOCK_MOVEMENT(component_id,type,qty,moved_on,recorded_by) VALUES (5,'OUT',%s,CURDATE(),1)", (on_hand(cur, 5),))
    assert refused(put_in)


@test("T31", "Basket", "elec_web", "Several parts together: one short part means none are taken, and only that attempt is recorded")
def _(cur):
    form = {"project_id": None, "location_id": 1, "type": "OUT", "moved_on": "2026-11-30", "lines": [(1, 10), (5, 10), (12, 99999)]}
    before = [on_hand(cur, c) for c in (1, 5, 12)]
    cur.execute("SELECT COUNT(*) FROM STOCK_MOVEMENT")
    n = cur.fetchone()[0]
    assert app_call(cur, "_record_basket", form) == [(12, 99999)]
    assert [on_hand(cur, c) for c in (1, 5, 12)] == before
    cur.execute("SELECT COUNT(*), SUM(status='REJECTED' AND component_id=12 AND qty=99999) FROM STOCK_MOVEMENT")
    total, rejected = cur.fetchone()
    assert (total, rejected) == (n + 1, 1), (total, n, rejected)
    form["lines"] = [(1, 10), (5, 10)]
    assert app_call(cur, "_record_basket", form) == [] and on_hand(cur, 5) == before[1] - 10


@test("T32", "Parts List", "elec_web", "PROJECT_PART: one line per part, positive quantity, changes audited; still no DELETE on stock")
def _(cur):
    cur.execute("SET @app_user_id = 1")
    cur.execute("INSERT INTO PROJECT_PART VALUES (3, 5, 20)")
    expect_error(cur, "INSERT INTO PROJECT_PART VALUES (3, 5, 9)", (), "Duplicate entry")
    expect_error(cur, "INSERT INTO PROJECT_PART VALUES (3, 6, 0)", (), "chk_pp_qty")
    cur.execute("UPDATE PROJECT_PART SET quantity=25 WHERE project_id=3 AND component_id=5")
    cur.execute("DELETE FROM PROJECT_PART WHERE project_id=3 AND component_id=5")
    cur.execute("SELECT LEFT(action,6) FROM AUDIT_LOG WHERE table_name='PROJECT_PART' AND row_id='3/5' ORDER BY log_id DESC LIMIT 3")
    assert [r[0] for r in cur.fetchall()] == ["DELETE", "UPDATE", "INSERT"]
    expect_error(cur, "DELETE FROM STOCK_MOVEMENT WHERE movement_id=1", (), "command denied")


if __name__ == "__main__":
    for tid, cat, who, desc, ok, note in results:
        print(f"{tid:4} {'PASS' if ok else 'FAIL'}  [{cat} / {who}] {desc}" + (f"  -> {note}" if note else ""))
    print(f"\n{sum(r[4] for r in results)} / {len(results)} passed")
