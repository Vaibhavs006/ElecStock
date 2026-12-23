"""Flask app: Inventory Management System for Electrical Components."""
import io
import os
import secrets
from datetime import date, datetime, timedelta
from functools import wraps
from itertools import groupby

import mysql.connector
import segno
from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import sqlview
from audit_text import describe
from db import call_proc, execute, mongo, query, transaction
from exports import to_csv, to_pdf
from forecasting import forecast_all
from photos import MAX_UPLOAD, get_photo, photo_versions, remove_photo, save_photo
from planning import alerts, project_parts, reorder_suggestions, runs_out
from validators import (CATEGORIES, ROLES, db_error_message, validate_basket, validate_component, validate_delivery,
                        validate_location, validate_login, validate_po, validate_po_item, validate_price,
                        validate_project, validate_project_part, validate_reorder, validate_search, validate_supplier,
                        validate_transfer, validate_user)

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
    MAX_CONTENT_LENGTH=64 * 1024,
)

if os.getenv("BEHIND_HTTPS") == "1":  # set by serve_demo.py: visitors arrive over https only
    app.config["SESSION_COOKIE_SECURE"] = True

MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15
_DUMMY_HASH = generate_password_hash("timing-equaliser")


# ---------------------------------------------------------------- web security
def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def check_csrf():
    if request.endpoint == "component_photo":
        request.max_content_length = MAX_UPLOAD
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            abort(400, "This page was open too long. Go back, reload it and try again.")


@app.after_request
def security_headers(resp):
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; "
        "style-src 'self' https://cdn.jsdelivr.net; font-src 'self' https://cdn.jsdelivr.net; img-src 'self' data:; frame-ancestors 'none'")
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["X-Robots-Tag"] = "noindex"
    if "user_id" in session:
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


# ---------------------------------------------------------------- "Show the SQL"
_last_save = {}  # what the previous form did, kept until the page it redirects to has shown it


@app.before_request
def start_sql_trace():
    sqlview.stop()
    if session.get("show_sql") and request.endpoint not in ("static", "login", "component_photo", "component_qr"):
        sqlview.start()


@app.after_request
def keep_saved_sql(resp):
    if sqlview.is_on():
        log = sqlview.stop()
        if request.method == "POST" and resp.status_code == 302 and request.endpoint != "sql_switch":
            while len(_last_save) >= 100:
                _last_save.pop(next(iter(_last_save)))
            _last_save[session.get("csrf")] = log
    return resp


def sql_panel():
    """Called at the very end of a page, when all its queries have run."""
    if not session.get("show_sql"):
        return None
    saved = _last_save.pop(session.get("csrf"), None)
    return {"saved": sqlview.explain(saved) if saved else None, "page": sqlview.explain(sqlview.entries())}


app.jinja_env.globals["sql_panel"] = sql_panel
# neighbours with the same value of `key` together, keeping the order they ran in
app.jinja_env.filters["groupby_run"] = lambda rows, key: [(k, list(v)) for k, v in groupby(rows, lambda r: r.get(key, False))]


@app.route("/show-sql", methods=["POST"])
def sql_switch():
    if "user_id" not in session:
        return redirect(url_for("login"))
    session["show_sql"] = not session.get("show_sql")
    target = safe_next(request.form.get("next"))
    return redirect(target + "#sql" if session["show_sql"] and "#" not in target else target)


def safe_next(target):
    """Only allow redirects to a local path (blocks open redirects such as //evil.com)."""
    return target if target and target.startswith("/") and target[1:2] not in ("/", "\\") else url_for("dashboard")


# ---------------------------------------------------------------- auth
def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if "user_id" not in session:
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return view(*a, **kw)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*a, **kw):
        if session.get("role") != "ADMIN":
            abort(403)
        return view(*a, **kw)
    return wrapped


def uid():
    return session.get("user_id")


def current_alerts():
    if "alerts" not in g:
        with sqlview.shared():
            g.alerts = alerts(date.today()) if "user_id" in session else []
    return g.alerts


app.jinja_env.globals["current_alerts"] = current_alerts
def photo_url(part_number):
    if "photos" not in g:
        with sqlview.shared():
            g.photos = photo_versions()
    v = g.photos.get(part_number)
    return url_for("component_photo", part_number=part_number, v=v) if v else None


def page_of(total, size):
    """Page numbers for a list: which one was asked for, how many there are, and where it starts."""
    pages = max(1, -(-total // size))
    page = min(max(request.args.get("page", 1, type=int), 1), pages)
    return {"page": page, "pages": pages, "total": total, "size": size, "offset": (page - 1) * size}


app.jinja_env.globals["photo_url"] = photo_url
app.jinja_env.filters["money"] = lambda v: f"₹{float(v):,.0f}" if float(v) >= 100 else f"₹{float(v):,.2f}"
app.jinja_env.filters["nice"] = lambda d: f"{d.day} {d:%b %Y}"
app.jinja_env.filters["n"] = lambda v: f"{int(v):,}"


def flash_errors(errors):
    n = len(errors)
    flash("Not saved yet. Please check the highlighted field." if n == 1 else
          f"Not saved yet. Please check the {n} highlighted fields.", "danger")


def locations():
    return query("SELECT * FROM LOCATION ORDER BY location_id")


def like(q):
    """A LIKE pattern that finds q anywhere, treating % and _ as ordinary characters."""
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def day_arg(name):
    v = request.args.get(name, "").strip()
    try:
        return date.fromisoformat(v) if v else None
    except ValueError:
        abort(400, "Dates must look like 2026-11-30")


def monthly_use(component_id):
    rows = query("SELECT YEAR(moved_on) y, MONTH(moved_on) m, SUM(qty) q FROM v_demand WHERE component_id=%s "
                 "GROUP BY YEAR(moved_on), MONTH(moved_on) ORDER BY y, m", (component_id,))
    return {"labels": [date(r["y"], r["m"], 1).strftime("%b %y") for r in rows], "values": [int(r["q"]) for r in rows]}


def stock_map():
    """{component: {location: on hand}} for the live "available" line on the forms."""
    out = {}
    for row in query("SELECT component_id, location_id, on_hand FROM v_location_stock"):
        out.setdefault(row["component_id"], {})[row["location_id"]] = int(row["on_hand"])
    return out


@app.route("/login", methods=["GET", "POST"])
def login():
    errors, form = {}, {}
    if request.method == "POST":
        form, errors = validate_login(request.form)
        if not errors:
            u = query("SELECT *, locked_until > NOW() AS is_locked FROM APP_USER WHERE username=%s",
                      (form["username"],), one=True)
            if u and u["is_locked"]:
                flash(f"Too many failed attempts. This account is locked for {LOCK_MINUTES} minutes.", "danger")
            elif u and check_password_hash(u["password_hash"], form["password"]):
                execute("UPDATE APP_USER SET failed_logins=0, locked_until=NULL WHERE user_id=%s",
                        (u["user_id"],), user_id=u["user_id"])
                session.clear()  # rotate the session on login
                session.permanent = True
                session.update(user_id=u["user_id"], username=u["username"], role=u["role"])
                return redirect(safe_next(request.args.get("next")))
            else:
                if u:
                    execute("UPDATE APP_USER SET failed_logins = failed_logins + 1, "
                            "locked_until = IF(failed_logins >= %s, NOW() + INTERVAL %s MINUTE, NULL) "
                            "WHERE user_id=%s", (MAX_FAILED_LOGINS, LOCK_MINUTES, u["user_id"]))
                else:
                    check_password_hash(_DUMMY_HASH, form["password"])  # same work for unknown users
                # identical message for unknown user and wrong password
                flash("Invalid username or password.", "danger")
    return render_template("login.html", errors=errors, form=form)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.errorhandler(403)
def forbidden(_):
    return render_template("error.html", title="Admins only", msg="Your account can't open this page. Ask an admin if you need something changed here."), 403


@app.errorhandler(400)
def bad_request(e):
    return render_template("error.html", title="That didn't work", msg=e.description), 400


@app.errorhandler(404)
def not_found(_):
    return render_template("error.html", title="Page not found", msg="It may have been removed, or the link is wrong."), 404


@app.errorhandler(413)
def too_large(_):
    return render_template("error.html", title="Too large", msg="That was too large to save. Photos can be up to 10 MB."), 413


# ---------------------------------------------------------------- dashboard
@app.route("/")
@login_required
def dashboard():
    stock = query("SELECT * FROM v_current_stock ORDER BY part_number")
    low = [s for s in stock if s["on_hand"] <= s["reorder_level"]]
    first = (low or stock)[0]["component_id"] if stock else None
    sel = request.args.get("component_id", type=int) or first
    today = date.today()
    return render_template(
        "dashboard.html", stock=stock, n_parts=len(stock), n_locations=len(locations()), low=len(low), sel=sel, today=today,
        orders=query("SELECT COUNT(*) n, COALESCE(SUM(promised_date < %s),0) late FROM PURCHASE_ORDER WHERE status='OPEN'",
                     (today,), one=True),
        deadline=query("SELECT name, deadline_date FROM PROJECT WHERE deadline_date >= %s ORDER BY deadline_date LIMIT 1",
                       (today,), one=True),
        recent=movement_rows(limit=8),
        usage=monthly_use(sel),
        greeting="Good morning" if datetime.now().hour < 12 else "Good afternoon" if datetime.now().hour < 17 else "Good evening")


@app.route("/inventory")
@login_required
def inventory():
    today, fc = date.today(), forecast_all()
    stock = query("SELECT s.*, p.unit_price, s.on_hand * p.unit_price AS value FROM v_current_stock s "
                  "LEFT JOIN v_component_price p USING(component_id) ORDER BY category, part_number")
    for s in stock:
        s["until"] = runs_out(s["on_hand"], fc[s["component_id"]]["ma_next"], today)
    return render_template("inventory.html", stock=stock, today=today, value=sum(s["value"] or 0 for s in stock))


# ---------------------------------------------------------------- admin: components & suppliers
@app.route("/components/new", methods=["GET", "POST"])
@admin_required
def add_component():
    errors, form = {}, {}
    if request.method == "POST":
        form, errors = validate_component(request.form)
        if not errors:
            try:
                new = execute("INSERT INTO COMPONENT(part_number,name,category,reorder_level) VALUES (%s,%s,%s,%s)",
                              (form["part_number"], form["name"], form["category"], form["reorder_level"]), user_id=uid())
                flash(f"{form['part_number']} added", "success")
                return redirect(url_for("component_detail", component_id=new))
            except mysql.connector.Error as e:
                field, msg = db_error_message(e)
                errors[field or "_form"] = msg
        if errors:
            flash_errors(errors)
    return render_template("component_form.html", errors=errors, form=form, categories=CATEGORIES, component=None)


@app.route("/components/<int:component_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_component(component_id):
    c = query("SELECT * FROM COMPONENT WHERE component_id=%s", (component_id,), one=True) or abort(404)
    errors, form = {}, c
    if request.method == "POST":
        # part_number links to the MongoDB spec document, so it is fixed after creation
        form, errors = validate_component({**request.form.to_dict(), "part_number": c["part_number"]})
        if not errors:
            try:
                execute("UPDATE COMPONENT SET name=%s, category=%s, reorder_level=%s WHERE component_id=%s",
                        (form["name"], form["category"], form["reorder_level"], component_id), user_id=uid())
                flash("Changes saved", "success")
                return redirect(url_for("component_detail", component_id=component_id))
            except mysql.connector.Error as e:
                field, msg = db_error_message(e)
                errors[field or "_form"] = msg
        flash_errors(errors)
    return render_template("component_form.html", errors=errors, form=form, categories=CATEGORIES, component=c)


@app.route("/suppliers", methods=["GET", "POST"])
@login_required
def suppliers():
    errors, form = {}, {}
    if request.method == "POST":
        if session["role"] != "ADMIN":
            abort(403)
        form, errors = validate_supplier(request.form)
        if not errors:
            try:
                execute("INSERT INTO SUPPLIER(name,phone,email) VALUES (%s,%s,%s)",
                        (form["name"], form["phone"] or None, form["email"] or None), user_id=uid())
                flash(f"Supplier {form['name']} added", "success")
                return redirect(url_for("suppliers"))
            except mysql.connector.Error as e:
                field, msg = db_error_message(e)
                errors[field or "_form"] = msg
        flash_errors(errors)
    return render_template("suppliers.html",
                           suppliers=query("SELECT s.*, r.delivered_orders, r.on_time_orders, r.avg_delay_days FROM SUPPLIER s "
                                           "JOIN v_supplier_reliability r USING(supplier_id) "
                                           "ORDER BY r.avg_delay_days IS NULL, r.avg_delay_days"),
                           errors=errors, form=form)


# ---------------------------------------------------------------- projects
@app.route("/projects", methods=["GET", "POST"])
@login_required
def projects():
    errors, form = {}, {}
    if request.method == "POST":
        if session["role"] != "ADMIN":
            abort(403)
        form, errors = validate_project(request.form)
        if not errors:
            new = execute("INSERT INTO PROJECT(name,team,deadline_date) VALUES (%s,%s,%s)",
                          (form["name"], form["team"] or None, form["deadline_date"]), user_id=uid())
            flash(f"{form['name']} added. Now list the parts it needs.", "success")
            return redirect(url_for("project_detail", project_id=new))
        flash_errors(errors)
    rows = query("SELECT p.*, COALESCE(SUM(d.qty),0) AS issued, COALESCE(SUM(d.qty * pr.unit_price),0) AS cost, "
                 "(SELECT COUNT(*) FROM PROJECT_PART pp WHERE pp.project_id=p.project_id) AS listed "
                 "FROM PROJECT p LEFT JOIN v_demand d USING(project_id) LEFT JOIN v_component_price pr "
                 "ON pr.component_id=d.component_id GROUP BY p.project_id "
                 "ORDER BY p.deadline_date < CURDATE(), ABS(DATEDIFF(p.deadline_date, CURDATE()))")
    for p in rows:
        parts = project_parts(p["project_id"]) if p["listed"] else []
        need = sum(x["need"] for x in parts)
        p["percent"] = 100 * sum(min(x["taken"], x["need"]) for x in parts) // need if need else 0
        p["short"] = sum(1 for x in parts if x["short"])
    return render_template("projects.html", projects=rows, errors=errors, form=form, today=date.today())


@app.route("/projects/<int:project_id>", methods=["GET", "POST"])
@login_required
def project_detail(project_id):
    p = query("SELECT * FROM PROJECT WHERE project_id=%s", (project_id,), one=True) or abort(404)
    comps = query("SELECT component_id, part_number FROM COMPONENT ORDER BY part_number")
    errors, form, action = {}, {}, request.form.get("action")
    here = redirect(url_for("project_detail", project_id=project_id))
    if request.method == "POST":
        if action != "order" and session["role"] != "ADMIN":
            abort(403)
        if action == "edit":
            form, errors = validate_project(request.form)
            if not errors:
                execute("UPDATE PROJECT SET name=%s, team=%s, deadline_date=%s WHERE project_id=%s",
                        (form["name"], form["team"] or None, form["deadline_date"], project_id), user_id=uid())
                flash("Changes saved", "success")
                return here
        elif action == "add_part":
            form, errors = validate_project_part(request.form, {c["component_id"] for c in comps})
            if not errors:
                execute("INSERT INTO PROJECT_PART(project_id,component_id,quantity) VALUES (%s,%s,%s) "
                        "ON DUPLICATE KEY UPDATE quantity = VALUES(quantity)",
                        (project_id, form["component_id"], form["quantity"]), user_id=uid())
                return here
        elif action == "remove_part":
            execute("DELETE FROM PROJECT_PART WHERE project_id=%s AND component_id=%s",
                    (project_id, request.form.get("component_id", type=int)), user_id=uid())
            return here
        elif action == "order":
            new = transaction(lambda cur: _order_missing(cur, project_id), user_id=uid())
            if new:
                flash("Created order " + " and ".join(f"#{n}" for n in new), "success")
                return redirect(url_for("po_detail", po_id=new[0]) if len(new) == 1 else url_for("pos"))
            flash("Nothing left to order for this project.", "success")
            return here
        else:
            abort(400, "Unknown action")
        flash_errors(errors)
    parts = project_parts(project_id)
    taken = query("SELECT d.component_id, c.part_number, c.name, c.category, SUM(d.qty) q, SUM(d.qty) * MAX(pr.unit_price) AS cost "
                  "FROM v_demand d JOIN COMPONENT c USING(component_id) LEFT JOIN v_component_price pr USING(component_id) "
                  "WHERE d.project_id=%s GROUP BY d.component_id, c.part_number, c.name, c.category ORDER BY cost DESC", (project_id,))
    ready = [r for r in parts if r["left"] and r["on_hand"]]
    return render_template("project_detail.html", p=p, parts=parts, taken=taken, components=comps, errors=errors, form=form,
                           action=action, today=date.today(), cost=sum(t["cost"] or 0 for t in taken),
                           to_come=sum(r["left"] * (r["unit_price"] or 0) for r in parts),
                           take_url=url_for("movements", project_id=project_id, component_id=[r["component_id"] for r in ready],
                                            qty=[min(r["left"], r["on_hand"]) for r in ready]) if ready else None)


# ---------------------------------------------------------------- stock movements
def movement_rows(where="1=1", params=(), limit=15, offset=0):
    """Entries, newest first. `where` is always one of this file's own constants; values go in params."""
    rows = query("SELECT m.*, c.part_number, c.category, l.name location, p.name project, usr.username, "
                 "rv.movement_id AS undone_by FROM STOCK_MOVEMENT m "
                 "JOIN COMPONENT c USING(component_id) JOIN LOCATION l USING(location_id) "
                 "JOIN APP_USER usr ON usr.user_id=m.recorded_by LEFT JOIN PROJECT p USING(project_id) "
                 "LEFT JOIN STOCK_MOVEMENT rv ON rv.reverses_id=m.movement_id "
                 f"WHERE {where} ORDER BY m.movement_id DESC LIMIT %s OFFSET %s", tuple(params) + (limit, offset))
    for m in rows:
        m["can_undo"] = _undo_problem(m) is None
    return rows


def _undo_problem(m):
    """Why this entry cannot be undone, or None if it can."""
    if m["status"] != "OK":
        return "That entry was rejected, so there is nothing to undo."
    if m["po_id"]:
        return "Parts from a delivery can't be undone here. Take them out instead."
    if m["transfer_id"]:
        return "To undo a transfer, move the parts back on the Locations page."
    if m["reverses_id"]:
        return "That entry is itself an undo."
    if m.get("undone_by"):
        return "That entry has already been undone."
    if m["recorded_by"] != uid() and session.get("role") != "ADMIN":
        return "Only the person who recorded an entry, or an admin, can undo it."
    return None


class NotUndone(Exception):
    pass


def _undo(cur, movement_id):
    """Adds the opposite entry. The original is never changed, so the history stays complete."""
    cur.execute("SELECT m.*, u.movement_id AS undone_by FROM STOCK_MOVEMENT m LEFT JOIN STOCK_MOVEMENT u "
                "ON u.reverses_id=m.movement_id WHERE m.movement_id=%s", (movement_id,))
    m = cur.fetchone() or abort(404)
    if problem := _undo_problem(m):
        raise NotUndone(problem)
    cur.execute("INSERT INTO STOCK_MOVEMENT(component_id,project_id,location_id,reverses_id,type,qty,moved_on,recorded_by) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (m["component_id"], m["project_id"], m["location_id"], movement_id,
                 "IN" if m["type"] == "OUT" else "OUT", m["qty"], date.today(), uid()))
    cur.execute("SELECT status FROM STOCK_MOVEMENT WHERE movement_id=%s", (cur.lastrowid,))
    if cur.fetchone()["status"] == "REJECTED":  # leaving here rolls everything back
        raise NotUndone("Some of those parts have been used since, so this can't be undone any more.")


@app.route("/movements/<int:movement_id>/undo", methods=["POST"])
@login_required
def undo_movement(movement_id):
    try:
        transaction(lambda cur: _undo(cur, movement_id), user_id=uid())
        flash("Undone. The stock is back to what it was.", "success")
    except NotUndone as e:
        flash(str(e), "danger")
    except mysql.connector.IntegrityError as e:
        flash(db_error_message(e)[1], "danger")
    return redirect(safe_next(request.form.get("next")))


def _record_basket(cur, form):
    """Records every line, or none. Returns [(component, qty)] of the lines the trigger rejected."""
    sql = ("INSERT INTO STOCK_MOVEMENT(component_id,project_id,location_id,type,qty,moved_on,recorded_by) "
           "VALUES (%s,%s,%s,%s,%s,%s,%s)")

    def add(cid, qty):
        cur.execute(sql, (cid, form["project_id"], form["location_id"], form["type"], qty, form["moved_on"], uid()))
        cur.execute("SELECT status FROM STOCK_MOVEMENT WHERE movement_id=%s", (cur.lastrowid,))
        return cur.fetchone()["status"] == "OK"
    cur.execute("SAVEPOINT basket")
    short = [(cid, qty) for cid, qty in form["lines"] if not add(cid, qty)]
    if short:  # take nothing, but keep the rejected attempts on record. The components stay locked throughout.
        cur.execute("ROLLBACK TO SAVEPOINT basket")
        for cid, qty in short:
            add(cid, qty)
    return short


@app.route("/movements", methods=["GET", "POST"])
@login_required
def movements():
    done, short, errors = None, [], {}
    components = query("SELECT * FROM v_current_stock ORDER BY part_number")
    parts = {c["component_id"]: c["part_number"] for c in components}
    projects = query("SELECT * FROM PROJECT ORDER BY deadline_date DESC")
    locs = locations()
    # links from QR codes and project lists open this page with the lines filled in
    ids, qtys = request.args.getlist("component_id", type=int), request.args.getlist("qty")
    form = {"project_id": request.args.get("project_id", type=int),
            "raw": [{"component_id": c, "qty": qtys[i] if i < len(qtys) else ""} for i, c in enumerate(ids)]}
    if request.method == "POST":
        form, errors = validate_basket(request.form, set(parts), {p["project_id"] for p in projects},
                                       {x["location_id"] for x in locs})
        if not errors and request.form.get("fit"):  # "take what's there"
            have = stock_map()
            fits = [(c, min(q, have.get(c, {}).get(form["location_id"], 0))) for c, q in form["lines"]]
            form["lines"] = [(c, q) for c, q in fits if q > 0]
            if not form["lines"]:
                errors["_form"] = "None of these parts are at that location."
        if not errors:
            try:
                short = transaction(lambda cur: _record_basket(cur, form), user_id=uid())
                if not short:
                    done, form = form, {"raw": []}
            except mysql.connector.Error as e:
                field, msg = db_error_message(e)
                errors[field or "_form"] = msg
        if errors:
            flash_errors(errors)
    stock = stock_map()
    place = {x["location_id"]: x["name"] for x in locs}
    return render_template(
        "movements.html", done=done, parts=parts, place=place, components=components, projects=projects, locations=locs,
        short=[(parts[c], q, stock.get(c, {}).get(form["location_id"], 0)) for c, q in short],
        stock_map=stock, errors=errors, form=form, recent=movement_rows(limit=10), today=date.today())


@app.route("/history")
@login_required
def history():
    where, params = ["1=1"], []

    def add(sql, value):
        if value:
            where.append(sql)
            params.append(value)
    add("m.component_id=%s", request.args.get("component_id", type=int))
    add("m.project_id=%s", request.args.get("project_id", type=int))
    kind = request.args.get("kind")
    if kind in ("OUT", "IN"):
        where.append("m.status='OK' AND m.transfer_id IS NULL")
        add("m.type=%s", kind)
    elif kind == "transfer":
        where.append("m.transfer_id IS NOT NULL")
    elif kind == "rejected":
        where.append("m.status='REJECTED'")
    add("m.moved_on>=%s", day_arg("from"))
    add("m.moved_on<=%s", day_arg("to"))
    sql = " AND ".join(where)
    pg = page_of(query(f"SELECT COUNT(*) n FROM STOCK_MOVEMENT m WHERE {sql}", params, one=True)["n"], 25)
    return render_template("history.html", rows=movement_rows(sql, params, pg["size"], pg["offset"]), pg=pg,
                           components=query("SELECT component_id, part_number FROM COMPONENT ORDER BY part_number"),
                           projects=query("SELECT project_id, name FROM PROJECT ORDER BY name"))


# ---------------------------------------------------------------- locations & transfers
def _transfer(cur, form):
    """Move stock between locations: an OUT and an IN saved together. Returns the trigger's decision on the OUT."""
    cur.execute("INSERT INTO STOCK_TRANSFER(created_by) VALUES (%s)", (uid(),))
    tid = cur.lastrowid
    sql = ("INSERT INTO STOCK_MOVEMENT(component_id,location_id,transfer_id,type,qty,moved_on,recorded_by) "
           "VALUES (%s,%s,%s,%s,%s,%s,%s)")
    cur.execute(sql, (form["component_id"], form["from_id"], tid, "OUT", form["qty"], date.today(), uid()))
    cur.execute("SELECT status FROM STOCK_MOVEMENT WHERE movement_id=%s", (cur.lastrowid,))
    status = cur.fetchone()["status"]
    if status == "OK":  # a rejected OUT is kept on record, but nothing arrives
        cur.execute(sql, (form["component_id"], form["to_id"], tid, "IN", form["qty"], date.today(), uid()))
    return status


@app.route("/locations", methods=["GET", "POST"])
@login_required
def stock_locations():
    locs = locations()
    components = query("SELECT component_id, part_number FROM COMPONENT ORDER BY part_number")
    errors, form = {}, {}
    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "add_location":
                if session["role"] != "ADMIN":
                    abort(403)
                form, errors = validate_location(request.form)
                if not errors:
                    execute("INSERT INTO LOCATION(name) VALUES (%s)", (form["name"],), user_id=uid())
                    flash(f"Location {form['name']} added", "success")
                    return redirect(url_for("stock_locations"))
            elif action == "transfer":
                form, errors = validate_transfer(request.form, {c["component_id"] for c in components},
                                                 {x["location_id"] for x in locs})
                if not errors:
                    if transaction(lambda cur: _transfer(cur, form), user_id=uid()) == "OK":
                        flash(f"Moved {form['qty']:,} units", "success")
                    else:
                        have = query("SELECT on_hand FROM v_location_stock WHERE component_id=%s AND location_id=%s",
                                     (form["component_id"], form["from_id"]), one=True)
                        flash(f"Not enough stock: only {int(have['on_hand']):,} at that location. Nothing was moved.", "danger")
                    return redirect(url_for("stock_locations"))
            else:
                abort(400, "Unknown action")
        except mysql.connector.Error as e:
            field, msg = db_error_message(e)
            errors[field or "_form"] = msg
        flash_errors(errors)
    stock = {}
    for row in query("SELECT * FROM v_location_stock ORDER BY part_number"):
        stock.setdefault((row["component_id"], row["part_number"]), {})[row["location_id"]] = row["on_hand"]
    recent = query("SELECT o.*, c.part_number, a.name src, b.name dst, u.username FROM STOCK_MOVEMENT o "
                   "JOIN COMPONENT c USING(component_id) JOIN LOCATION a ON a.location_id=o.location_id "
                   "JOIN APP_USER u ON u.user_id=o.recorded_by "
                   "LEFT JOIN STOCK_MOVEMENT i ON i.transfer_id=o.transfer_id AND i.type='IN' "
                   "LEFT JOIN LOCATION b ON b.location_id=i.location_id "
                   "WHERE o.transfer_id IS NOT NULL AND o.type='OUT' ORDER BY o.movement_id DESC LIMIT 10")
    return render_template("locations.html", locations=locs, components=components, stock=stock, recent=recent, stock_map=stock_map(),
                           errors=errors, form=form)


# ---------------------------------------------------------------- reorder suggestions
def _create_reorders(cur, posted):
    """One OPEN purchase order per supplier. Returns (errors, list of new PO ids)."""
    # only one person at a time: the next one sees these orders as "on order", so nothing is bought twice.
    # The lock is released when the connection closes, after the commit.
    cur.execute("SELECT GET_LOCK('elecstock_reorder', 10) AS ok")
    if not cur.fetchone()["ok"]:
        return {"_form": "Someone else is creating orders. Please try again."}, []
    clean, errors = validate_reorder(posted, reorder_suggestions())
    if errors:
        return errors, []
    return {}, _create_orders(cur, [(s["supplier"]["supplier_id"], s["component_id"], qty) for s, qty in clean["items"]],
                              clean["promised_date"])


def _create_orders(cur, lines, promised):
    """One open order per supplier for [(supplier, component, qty)]. Returns the new order numbers."""
    by_supplier, new = {}, []
    for supplier_id, component_id, qty in lines:
        by_supplier.setdefault(supplier_id, []).append((component_id, qty))
    for supplier_id, items in by_supplier.items():
        cur.execute("INSERT INTO PURCHASE_ORDER(supplier_id,order_date,promised_date,status) VALUES (%s,%s,%s,'OPEN')",
                    (supplier_id, date.today(), promised))
        new.append(cur.lastrowid)
        cur.executemany("INSERT INTO PO_ITEM(po_id,component_id,quantity) VALUES (%s,%s,%s)",
                        [(new[-1], c, q) for c, q in items])
    return new


def _order_missing(cur, project_id):
    cur.execute("SELECT GET_LOCK('elecstock_reorder', 10) AS ok")  # see _create_reorders
    if not cur.fetchone()["ok"]:
        abort(400, "Someone else is creating orders. Please try again.")
    return _create_orders(cur, [(r["supplier"]["supplier_id"], r["component_id"], r["short"])
                                for r in project_parts(project_id) if r["short"] and r["supplier"]],
                          date.today() + timedelta(days=7))


@app.route("/reorder", methods=["GET", "POST"])
@login_required
def reorder():
    errors = {}
    if request.method == "POST":
        errors, new = transaction(lambda cur: _create_reorders(cur, request.form), user_id=uid())
        if not errors:
            flash("Created order " + " and ".join(f"#{n}" for n in new), "success")
            return redirect(url_for("po_detail", po_id=new[0]) if len(new) == 1 else url_for("pos"))
        flash("Nothing was ordered yet. Please check the highlighted fields.", "danger")
    return render_template("reorder.html", suggestions=reorder_suggestions(), errors=errors,
                           today=date.today(), promised=date.today() + timedelta(days=7))


# ---------------------------------------------------------------- purchase orders
@app.route("/pos", methods=["GET", "POST"])
@login_required
def pos():
    errors, form = {}, {}
    sups = query("SELECT * FROM SUPPLIER ORDER BY name")
    if request.method == "POST":
        form, errors = validate_po(request.form, {s["supplier_id"] for s in sups})
        if not errors:
            try:
                po_id = execute("INSERT INTO PURCHASE_ORDER(supplier_id,order_date,promised_date,status) "
                                "VALUES (%s,%s,%s,'OPEN')",
                                (form["supplier_id"], form["order_date"], form["promised_date"]), user_id=uid())
                return redirect(url_for("po_detail", po_id=po_id))
            except mysql.connector.Error as e:
                field, msg = db_error_message(e)
                errors[field or "_form"] = msg
        flash_errors(errors)
    show, q = request.args.get("show", ""), " ".join(request.args.get("q", "").split())[:100]
    where = {"open": "po.status='OPEN'", "late": "po.status='OPEN' AND po.promised_date < CURDATE()",
             "delivered": "po.status='DELIVERED'", "cancelled": "po.status='CANCELLED'"}.get(show, "1=1")
    params = (like(q), like(q).replace("#", ""))
    where += " AND (s.name LIKE %s OR po.po_id LIKE %s)"
    pg = page_of(query(f"SELECT COUNT(*) n FROM PURCHASE_ORDER po JOIN SUPPLIER s USING(supplier_id) WHERE {where}",
                       params, one=True)["n"], 20)
    rows = query("SELECT po.*, s.name supplier, COUNT(i.component_id) n_items, COALESCE(SUM(i.quantity),0) total_qty, "
                 "SUM(i.quantity * cs.unit_price) AS cost "
                 "FROM PURCHASE_ORDER po JOIN SUPPLIER s USING(supplier_id) LEFT JOIN PO_ITEM i USING(po_id) "
                 "LEFT JOIN COMPONENT_SUPPLIER cs ON cs.component_id=i.component_id AND cs.supplier_id=po.supplier_id "
                 f"WHERE {where} GROUP BY po.po_id ORDER BY po.po_id DESC LIMIT %s OFFSET %s", params + (pg["size"], pg["offset"]))
    return render_template("pos.html", pos=rows, pg=pg, show=show, q=q, suppliers=sups, today=date.today(), errors=errors, form=form)


def _add_po_item(cur, po_id, form):
    # FOR SHARE holds the order open until this commits, so it cannot be delivered without the new item
    cur.execute("SELECT status FROM PURCHASE_ORDER WHERE po_id=%s FOR SHARE", (po_id,))
    if cur.fetchone()["status"] != "OPEN":
        abort(400, "This purchase order is already closed")
    cur.execute("INSERT INTO PO_ITEM(po_id,component_id,quantity) VALUES (%s,%s,%s) "
                "ON DUPLICATE KEY UPDATE quantity = quantity + VALUES(quantity)",
                (po_id, form["component_id"], form["quantity"]))


def _deliver_po(cur, po_id, delivered, location_id):
    """Close the order and book its stock together: if any step fails, none of it is saved."""
    # the UPDATE locks the order; "AND status='OPEN'" lets only one of two simultaneous deliveries through
    cur.execute("UPDATE PURCHASE_ORDER SET delivered_date=%s, status='DELIVERED' WHERE po_id=%s AND status='OPEN'",
                (delivered, po_id))
    if cur.rowcount != 1:
        abort(400, "This purchase order is already closed")
    # fixed component order, so two deliveries lock components in the same sequence
    cur.execute("SELECT component_id, quantity FROM PO_ITEM WHERE po_id=%s ORDER BY component_id", (po_id,))
    for it in cur.fetchall():
        cur.execute("INSERT INTO STOCK_MOVEMENT(component_id,po_id,location_id,type,qty,moved_on,recorded_by) "
                    "VALUES (%s,%s,%s,'IN',%s,%s,%s)",
                    (it["component_id"], po_id, location_id, it["quantity"], delivered, uid()))


@app.route("/pos/<int:po_id>", methods=["GET", "POST"])
@login_required
def po_detail(po_id):
    po = query("SELECT po.*, s.name supplier FROM PURCHASE_ORDER po JOIN SUPPLIER s USING(supplier_id) "
               "WHERE po_id=%s", (po_id,), one=True) or abort(404)
    comps = query("SELECT component_id, part_number FROM COMPONENT ORDER BY part_number")
    items = query("SELECT i.*, c.part_number, c.name, c.category, cs.unit_price FROM PO_ITEM i JOIN COMPONENT c USING(component_id) "
                  "LEFT JOIN COMPONENT_SUPPLIER cs ON cs.component_id=i.component_id AND cs.supplier_id=%s "
                  "WHERE po_id=%s", (po["supplier_id"], po_id))
    locs = locations()
    errors, form = {}, {}
    if request.method == "POST":
        action = request.form.get("action")
        if po["status"] != "OPEN":
            abort(400, "This purchase order is already closed")
        if action == "add_item":
            form, errors = validate_po_item(request.form, {c["component_id"] for c in comps})
            if not errors:
                try:
                    transaction(lambda cur: _add_po_item(cur, po_id, form), user_id=uid())
                    return redirect(url_for("po_detail", po_id=po_id))
                except mysql.connector.Error as e:
                    field, msg = db_error_message(e)
                    errors[field or "_form"] = msg
        elif action == "deliver":
            form, errors = validate_delivery(request.form, po["order_date"], len(items),
                                             {x["location_id"] for x in locs})
            if not errors:
                d = form["delivered_date"]
                transaction(lambda cur: _deliver_po(cur, po_id, form["delivered_date"], form["location_id"]), user_id=uid())
                flash("Delivered. The parts are now in stock.", "success")
                return redirect(url_for("po_detail", po_id=po_id))
        elif action == "cancel":
            # "AND status='OPEN'" so an order delivered a moment ago cannot be cancelled
            transaction(lambda cur: cur.execute("UPDATE PURCHASE_ORDER SET status='CANCELLED' WHERE po_id=%s "
                                                "AND status='OPEN'", (po_id,)), user_id=uid())
            flash(f"Order #{po_id} cancelled", "success")
            return redirect(url_for("pos"))
        else:
            abort(400, "Unknown action")
        flash_errors(errors)
    return render_template("po_detail.html", po=po, items=items, today=date.today(), components=comps, locations=locs,
                           errors=errors, form=form)


# ---------------------------------------------------------------- reports
@app.route("/reliability")
@login_required
def reliability():
    return redirect(url_for("suppliers"))  # now part of the suppliers page


@app.route("/forecast", methods=["GET", "POST"])
@login_required
def forecast():
    comps = query("SELECT component_id, part_number, name FROM COMPONENT ORDER BY part_number")
    if request.method == "POST":  # recompute the stored-procedure forecasts
        for c in comps:
            call_proc("sp_forecast_component", (c["component_id"],), user_id=uid())
        flash("Forecast saved for every part", "success")
        return redirect(url_for("forecast", component_id=request.form.get("component_id", type=int)))
    fc = forecast_all()
    sp = {r["component_id"]: r for r in query("SELECT f.* FROM FORECAST f JOIN "
          "(SELECT component_id, MAX(forecast_month) fm FROM FORECAST GROUP BY component_id) x "
          "ON x.component_id=f.component_id AND x.fm=f.forecast_month")}
    table = [dict(c, fc=fc[c["component_id"]], sp=sp.get(c["component_id"])) for c in comps]
    sel = request.args.get("component_id", type=int)
    chosen = next((t for t in table if t["component_id"] == sel), table[0])
    return render_template("forecast.html", table=table, chosen=chosen, sel=chosen["component_id"])


def _export_stock():
    rows = query("SELECT s.*, s.on_hand * p.unit_price AS value FROM v_current_stock s "
                 "LEFT JOIN v_component_price p USING(component_id) ORDER BY category, part_number")
    return "Current stock", ["Part number", "Name", "Category", "On hand", "Reorder level", "Status", "Value (INR)"], [
        (x["part_number"], x["name"], x["category"], x["on_hand"], x["reorder_level"],
         "LOW" if x["on_hand"] <= x["reorder_level"] else "OK", x["value"]) for x in rows]


def _export_movements():
    lo, hi = day_arg("from"), day_arg("to")
    rows = query("SELECT m.*, c.part_number, l.name location, p.name project, u.username FROM STOCK_MOVEMENT m "
                 "JOIN COMPONENT c USING(component_id) JOIN LOCATION l USING(location_id) "
                 "LEFT JOIN PROJECT p USING(project_id) JOIN APP_USER u ON u.user_id=m.recorded_by "
                 "WHERE (%s IS NULL OR m.moved_on >= %s) AND (%s IS NULL OR m.moved_on <= %s) "
                 "ORDER BY m.moved_on, m.movement_id", (lo, lo, hi, hi))
    span = f" from {lo}" * bool(lo) + f" to {hi}" * bool(hi)
    return f"Stock movements{span}", ["ID", "Date", "Part number", "Type", "Qty", "Status", "Location", "PO",
                                      "Transfer", "Project", "Recorded by"], [
        (x["movement_id"], x["moved_on"], x["part_number"], x["type"], x["qty"], x["status"], x["location"],
         x["po_id"], x["transfer_id"], x["project"], x["username"]) for x in rows]


def _export_orders():
    rows = query("SELECT po.*, s.name supplier, c.part_number, i.quantity, cs.unit_price "
                 "FROM PURCHASE_ORDER po JOIN SUPPLIER s USING(supplier_id) LEFT JOIN PO_ITEM i USING(po_id) "
                 "LEFT JOIN COMPONENT c ON c.component_id=i.component_id "
                 "LEFT JOIN COMPONENT_SUPPLIER cs ON cs.component_id=i.component_id AND cs.supplier_id=po.supplier_id "
                 "ORDER BY po.po_id, c.part_number")
    return "Purchase orders", ["PO", "Supplier", "Ordered", "Promised", "Delivered", "Status", "Part number", "Qty",
                               "Current unit price (INR)"], [
        (x["po_id"], x["supplier"], x["order_date"], x["promised_date"], x["delivered_date"], x["status"],
         x["part_number"], x["quantity"], x["unit_price"]) for x in rows]


def _export_reliability():
    rows = query("SELECT * FROM v_supplier_reliability ORDER BY avg_delay_days")
    return "Supplier reliability", ["Supplier", "Delivered orders", "On time", "Average delay (days)"], [
        (x["name"], x["delivered_orders"], x["on_time_orders"] or 0, x["avg_delay_days"]) for x in rows]


def _export_forecast():
    fc = forecast_all()
    return "Demand forecast", ["Part number", "Name", "Month", "Moving average", "Exponential smoothing", "Seasonal",
                               "MAE (MA)", "MAE (ES)"], [
        (x["part_number"], x["name"], f["month"] and f["month"].strftime("%b %Y"), f["ma_next"], f["es_next"],
         "yes" if f["next_spike"] else "no", f["ma_mae"], f["es_mae"])
        for x in query("SELECT component_id, part_number, name FROM COMPONENT ORDER BY part_number")
        for f in [fc[x["component_id"]]]]


EXPORTS = {"stock": _export_stock, "movements": _export_movements, "orders": _export_orders,
           "reliability": _export_reliability, "forecast": _export_forecast}


@app.route("/export/<name>.<any(csv, pdf):fmt>")
@login_required
def export(name, fmt):
    title, headers, rows = EXPORTS.get(name, lambda: abort(404))()
    body = to_csv(headers, rows) if fmt == "csv" else to_pdf(title, headers, rows)
    return Response(body, mimetype="text/csv" if fmt == "csv" else "application/pdf", headers={
        "Content-Disposition": f'attachment; filename="elecstock-{name}-{date.today()}.{fmt}"'})


# ---------------------------------------------------------------- photos
@app.route("/photos/<part_number>", methods=["GET", "POST"])
@login_required
def component_photo(part_number):
    if request.method == "GET":
        data = get_photo(part_number) or abort(404)
        # the address changes with every new photo (?v=), so browsers may keep this one
        return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})
    if session["role"] != "ADMIN":
        abort(403)
    c = query("SELECT component_id FROM COMPONENT WHERE part_number=%s", (part_number,), one=True) or abort(404)
    if request.form.get("remove"):
        remove_photo(part_number)
        flash("Photo removed", "success")
    else:
        file = request.files.get("photo")
        problem = save_photo(part_number, file.stream) if file and file.filename else "Choose a photo first."
        flash(problem or "Photo saved", "danger" if problem else "success")
    return redirect(url_for("component_detail", component_id=c["component_id"]))


# ---------------------------------------------------------------- QR codes
@app.route("/components/<int:component_id>/qr.svg")
@login_required
def component_qr(component_id):
    query("SELECT 1 FROM COMPONENT WHERE component_id=%s", (component_id,), one=True) or abort(404)
    # PUBLIC_URL is the address a phone can reach, e.g. http://192.168.1.20:5050
    base = (os.getenv("PUBLIC_URL") or request.host_url).rstrip("/")
    out = io.BytesIO()
    segno.make(base + url_for("movements", component_id=component_id), error="m").save(out, kind="svg", scale=4)
    return Response(out.getvalue(), mimetype="image/svg+xml")


@app.route("/labels")
@login_required
def labels():
    local = not os.getenv("PUBLIC_URL") and request.host.split(":")[0] in ("127.0.0.1", "localhost")
    return render_template("labels.html", local=local,
                           components=query("SELECT component_id, part_number, name FROM COMPONENT ORDER BY part_number"))


@app.route("/components/<int:component_id>", methods=["GET", "POST"])
@login_required
def component_detail(component_id):
    c = query("SELECT * FROM v_current_stock WHERE component_id=%s", (component_id,), one=True) or abort(404)
    all_suppliers = query("SELECT supplier_id, name FROM SUPPLIER ORDER BY name")
    errors, form = {}, {}
    if request.method == "POST":  # set a supplier's price for this component
        if session["role"] != "ADMIN":
            abort(403)
        form, errors = validate_price(request.form, {s["supplier_id"] for s in all_suppliers})
        if not errors:
            try:
                execute("INSERT INTO COMPONENT_SUPPLIER(component_id,supplier_id,unit_price) VALUES (%s,%s,%s) "
                        "ON DUPLICATE KEY UPDATE unit_price = VALUES(unit_price)",
                        (component_id, form["supplier_id"], form["unit_price"]), user_id=uid())
                flash("Supplier price saved", "success")
                return redirect(url_for("component_detail", component_id=component_id))
            except mysql.connector.Error as e:
                field, msg = db_error_message(e)
                errors[field or "_form"] = msg
        flash_errors(errors)
    suppliers = query("SELECT s.*, cs.unit_price FROM COMPONENT_SUPPLIER cs JOIN SUPPLIER s USING(supplier_id) "
                      "WHERE component_id=%s ORDER BY unit_price", (component_id,))
    moves = movement_rows("m.component_id=%s", (component_id,), limit=12)
    fc = forecast_all()[component_id]
    spec = mongo()["component_specs"].find_one({"part_number": c["part_number"]}, {"_id": 0})
    return render_template("component_detail.html", c=c, suppliers=suppliers, moves=moves, spec=spec,
                           all_suppliers=all_suppliers, today=date.today(), usage=monthly_use(component_id),
                           until=runs_out(c["on_hand"], fc["ma_next"], date.today()),
                           price=min((x["unit_price"] for x in suppliers), default=None),
                           on_order=query("SELECT COALESCE(SUM(i.quantity),0) n FROM PO_ITEM i JOIN PURCHASE_ORDER po USING(po_id) "
                                          "WHERE po.status='OPEN' AND i.component_id=%s", (component_id,), one=True)["n"],
                           by_location=query("SELECT * FROM v_location_stock WHERE component_id=%s ORDER BY location_id",
                                             (component_id,)), errors=errors, form=form)


@app.route("/search")
@login_required
def search():
    q, errors = validate_search(request.args.get("q"))
    hits = []
    if q:
        col = mongo()["component_specs"]
        # $text treats the query as search terms, never as an operator, so user input cannot inject a filter
        docs = list(col.find({"$text": {"$search": q}}, {"_id": 0, "score": {"$meta": "textScore"}})
                    .sort([("score", {"$meta": "textScore"})]).limit(20))
        if docs:
            pns = [d["part_number"] for d in docs]
            ph = ",".join(["%s"] * len(pns))  # only placeholders are generated; values stay parameterized
            ids = {r["part_number"]: r for r in query(
                f"SELECT component_id, part_number, name, on_hand FROM v_current_stock WHERE part_number IN ({ph})", pns)}
            hits = [dict(d, mysql=ids.get(d["part_number"])) for d in docs]
        found = {h["part_number"] for h in hits}
        for m in query("SELECT * FROM v_current_stock WHERE part_number LIKE %s OR name LIKE %s ORDER BY part_number", (like(q), like(q))):
            if m["part_number"] not in found:
                spec = col.find_one({"part_number": m["part_number"]}, {"_id": 0}) or {}
                hits.insert(0, dict(spec, part_number=m["part_number"], category=m["category"], mysql=m))
    return render_template("search.html", q=q, hits=hits, errors=errors)


# ---------------------------------------------------------------- admin: audit & users
@app.route("/audit")
@admin_required
def audit():
    table = request.args.get("table") or None
    pg = page_of(query("SELECT COUNT(*) n FROM AUDIT_LOG WHERE (%s IS NULL OR table_name=%s)", (table, table), one=True)["n"], 50)
    rows = query("SELECT a.*, u.username FROM AUDIT_LOG a LEFT JOIN APP_USER u ON u.user_id=a.changed_by "
                 "WHERE (%s IS NULL OR a.table_name=%s) ORDER BY log_id DESC LIMIT %s OFFSET %s",
                 (table, table, pg["size"], pg["offset"]))
    parts = {r["component_id"]: r["part_number"] for r in query("SELECT component_id, part_number FROM COMPONENT")}
    names = {r["supplier_id"]: r["name"] for r in query("SELECT supplier_id, name FROM SUPPLIER")}
    places = {r["location_id"]: r["name"] for r in locations()}
    projects = {r["project_id"]: r["name"] for r in query("SELECT project_id, name FROM PROJECT")}
    for r in rows:
        r["text"] = describe(r["table_name"], r["action"], parts, names, places, projects)
    return render_template("audit.html", rows=rows, table=table, pg=pg)


@app.route("/admin/users", methods=["GET", "POST"])
@admin_required
def admin_users():
    errors, form = {}, {}
    if request.method == "POST" and request.form.get("action") == "create":
        form, errors = validate_user(request.form)
        if not errors:
            try:
                execute("INSERT INTO APP_USER(username,role,password_hash) VALUES (%s,%s,%s)",
                        (form["username"], form["role"], generate_password_hash(form["password"])), user_id=uid())
                flash(f"{form['username']} can now sign in", "success")
                return redirect(url_for("admin_users"))
            except mysql.connector.Error as e:
                field, msg = db_error_message(e)
                errors[field or "_form"] = msg
        flash_errors(errors)
    elif request.method == "POST":
        target = request.form.get("user_id", type=int)
        execute("UPDATE APP_USER SET failed_logins=0, locked_until=NULL WHERE user_id=%s", (target,), user_id=uid())
        flash("Account unlocked", "success")
        return redirect(url_for("admin_users"))
    users = query("SELECT user_id, username, role, failed_logins, locked_until, locked_until > NOW() AS is_locked "
                  "FROM APP_USER ORDER BY user_id")
    return render_template("admin_users.html", users=users, errors=errors, form=form, roles=ROLES)


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")  # HOST=0.0.0.0 lets phones on the same Wi-Fi open the app
    # the debugger can run any code, so it is never switched on when other devices can connect
    debug = host == "127.0.0.1" and os.getenv("FLASK_DEBUG", "1") == "1"
    app.run(host=host, debug=debug, port=int(os.getenv("PORT", "5050")))
