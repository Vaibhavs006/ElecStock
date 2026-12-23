"""Server-side validation (layer 2 of 3).

One validate_* function per form. Each returns (clean_values, errors) where
errors maps field name -> message. The browser checks (layer 1) can be
bypassed, and the database constraints (layer 3) are the final guarantee;
these checks give the user a clear message for every wrong field at once.
"""
import re
from datetime import date
from decimal import Decimal, InvalidOperation

CATEGORIES = ("Resistor", "Capacitor", "IC", "LED", "Transistor", "Other")
ROLES = ("MEMBER", "ADMIN")
MAX_QTY = 100000
MAX_LINES = 50

RE_USERNAME = re.compile(r"^[a-z][a-z0-9_]{2,49}$")
RE_PART = re.compile(r"^[A-Z0-9][A-Z0-9.-]{2,49}$")
RE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .,&()/+%'-]*$")
RE_PHONE = re.compile(r"^\+?[0-9 -]{7,20}$")
RE_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$")


def _int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _date(v):
    try:
        return date.fromisoformat(str(v).strip())
    except (TypeError, ValueError):
        return None


def validate_login(f):
    errors, username, password = {}, f.get("username", "").strip().lower(), f.get("password", "")
    if not username or len(username) > 50:
        errors["username"] = "Enter your username."
    if not password:
        errors["password"] = "Enter your password."
    return {"username": username, "password": password}, errors


def validate_component(f):
    e = {}
    pn = f.get("part_number", "").strip().upper()
    name = " ".join(f.get("name", "").split())
    cat = f.get("category", "")
    rl = _int(f.get("reorder_level"))
    if not RE_PART.match(pn):
        e["part_number"] = "3–50 characters: capital letters, digits, '.' and '-' only (e.g. RES-10K-0805)."
    if not 3 <= len(name) <= 120:
        e["name"] = "Name must be 3–120 characters."
    elif not RE_NAME.match(name):
        e["name"] = "Name may contain letters, digits, spaces and . , & ( ) / + % ' - only."
    if cat not in CATEGORIES:
        e["category"] = "Choose a category from the list."
    if rl is None:
        e["reorder_level"] = "Reorder level must be a whole number."
    elif not 0 <= rl <= MAX_QTY:
        e["reorder_level"] = f"Reorder level must be between 0 and {MAX_QTY}."
    return {"part_number": pn, "name": name, "category": cat, "reorder_level": rl}, e


def validate_supplier(f):
    e = {}
    name = " ".join(f.get("name", "").split())
    phone = f.get("phone", "").strip()
    email = f.get("email", "").strip().lower()
    if not 2 <= len(name) <= 120 or not RE_NAME.match(name):
        e["name"] = "Name must be 2–120 characters (letters, digits, spaces, . , & -)."
    if phone and not RE_PHONE.match(phone):
        e["phone"] = "Phone must be 7–20 digits; '+', spaces and '-' allowed."
    if email and (len(email) > 120 or not RE_EMAIL.match(email)):
        e["email"] = "Enter a valid e-mail address."
    if not phone and not email:
        e["phone"] = "Give at least a phone number or an e-mail address."
    return {"name": name, "phone": phone, "email": email}, e


def validate_price(f, supplier_ids):
    e = {}
    sid = _int(f.get("supplier_id"))
    try:
        price = Decimal(str(f.get("unit_price", "")).strip())
    except InvalidOperation:
        price = None
    if sid not in supplier_ids:
        e["supplier_id"] = "Choose a supplier from the list."
    if price is None or not price.is_finite() or not Decimal("0.01") <= price <= Decimal("9999999.99"):
        e["unit_price"] = "Price must be a number from 0.01 to 9999999.99."
    elif price != price.quantize(Decimal("0.01")):
        e["unit_price"] = "Price can have at most 2 decimal places."
    return {"supplier_id": sid, "unit_price": price}, e


def validate_project(f):
    e = {}
    name = " ".join(f.get("name", "").split())
    team = " ".join(f.get("team", "").split())
    d = _date(f.get("deadline_date"))
    if not 3 <= len(name) <= 120 or not RE_NAME.match(name):
        e["name"] = "Name must be 3–120 characters (letters, digits, spaces, . , & -)."
    if team and (len(team) > 80 or not RE_NAME.match(team)):
        e["team"] = "Team can be up to 80 characters (letters, digits, spaces, . , & -)."
    if d is None:
        e["deadline_date"] = "Enter a valid deadline date."
    elif not 2020 <= d.year <= 2100:
        e["deadline_date"] = "Deadline year must be between 2020 and 2100."
    return {"name": name, "team": team, "deadline_date": d}, e


def validate_user(f):
    e = {}
    username = f.get("username", "").strip().lower()
    role, pw = f.get("role", ""), f.get("password", "")
    if not RE_USERNAME.match(username):
        e["username"] = "3–50 characters: start with a letter, then letters, digits or '_'."
    if role not in ROLES:
        e["role"] = "Choose a role from the list."
    if not 8 <= len(pw) <= 128 or not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        e["password"] = "Password must be 8–128 characters with at least one letter and one digit."
    elif pw != f.get("confirm", ""):
        e["confirm"] = "Passwords do not match."
    return {"username": username, "role": role, "password": pw}, e


def validate_movement(f, component_ids, project_ids, location_ids, today=None):
    today = today or date.today()
    e = {}
    cid, pid = _int(f.get("component_id")), f.get("project_id") or None
    mtype, qty, d = f.get("type"), _int(f.get("qty")), _date(f.get("moved_on") or today.isoformat())
    if cid not in component_ids:
        e["component_id"] = "Choose a part."
    lid = _int(f.get("location_id"))
    if lid not in location_ids:
        e["location_id"] = "Choose a location from the list."
    if mtype not in ("IN", "OUT"):
        e["type"] = "Type must be IN or OUT."
    if qty is None or not 1 <= qty <= MAX_QTY:
        e["qty"] = f"Quantity must be a whole number from 1 to {MAX_QTY}."
    if pid is not None:
        pid = _int(pid)
        if pid not in project_ids:
            e["project_id"] = "Choose a project from the list or leave it blank."
    if d is None:
        e["moved_on"] = "Enter a valid date."
    elif d > today:
        e["moved_on"] = "Movement date cannot be in the future."
    elif d.year < 2020:
        e["moved_on"] = "Movement date is too far in the past."
    return {"component_id": cid, "project_id": pid, "location_id": lid, "type": mtype, "qty": qty, "moved_on": d}, e


def validate_basket(f, component_ids, project_ids, location_ids):
    """Several parts taken out (or put in) together. Line errors are keyed component_id_0, qty_0, component_id_1..."""
    pairs = list(zip(f.getlist("component_id"), f.getlist("qty")))[:MAX_LINES]
    pairs = [p for p in pairs if p[0] or p[1].strip()] or [("", "")]
    head, errors, lines = None, {}, {}
    for i, (cid, qty) in enumerate(pairs):
        head, e = validate_movement({**f.to_dict(), "component_id": cid, "qty": qty}, component_ids, project_ids, location_ids)
        errors.update({f"{k}_{i}" if k in ("component_id", "qty") else k: v for k, v in e.items()})
        if not e:  # the same part twice counts as one line
            lines[head["component_id"]] = lines.get(head["component_id"], 0) + head["qty"]
    raw = [{"component_id": _int(c), "qty": q} for c, q in pairs]
    return dict(head, lines=sorted(lines.items()), raw=raw), errors


def validate_project_part(f, component_ids):
    e = {}
    cid, qty = _int(f.get("component_id")), _int(f.get("quantity"))
    if cid not in component_ids:
        e["component_id"] = "Choose a part from the list."
    if qty is None or not 1 <= qty <= MAX_QTY:
        e["quantity"] = f"Quantity must be a whole number from 1 to {MAX_QTY}."
    return {"component_id": cid, "quantity": qty}, e


def validate_transfer(f, component_ids, location_ids):
    e = {}
    cid, src, dst, qty = (_int(f.get(k)) for k in ("component_id", "from_id", "to_id", "qty"))
    if cid not in component_ids:
        e["component_id"] = "Choose a part."
    if src not in location_ids:
        e["from_id"] = "Choose a location from the list."
    if dst not in location_ids:
        e["to_id"] = "Choose a location from the list."
    elif dst == src:
        e["to_id"] = "Choose a different location to move the parts to."
    if qty is None or not 1 <= qty <= MAX_QTY:
        e["qty"] = f"Quantity must be a whole number from 1 to {MAX_QTY}."
    return {"component_id": cid, "from_id": src, "to_id": dst, "qty": qty}, e


def validate_location(f):
    name = " ".join(f.get("name", "").split())
    e = {}
    if not 2 <= len(name) <= 80 or not RE_NAME.match(name):
        e["name"] = "Name must be 2–80 characters (letters, digits, spaces, . , & -)."
    return {"name": name}, e


def validate_reorder(f, suggestions, today=None):
    """Checks the ticked rows. Returns ({"promised_date", "items": [(suggestion, qty)]}, errors)."""
    today = today or date.today()
    e, items = {}, []
    by_id = {s["component_id"]: s for s in suggestions if s["supplier"]}
    for raw in f.getlist("pick"):
        s = by_id.get(_int(raw))
        if s is None:
            e["_form"] = "The suggestions have changed since you opened this page. Please check them again."
            continue
        qty = _int(f.get(f"qty_{s['component_id']}"))
        if qty is None or not 1 <= qty <= MAX_QTY:
            e[f"qty_{s['component_id']}"] = f"Enter 1 to {MAX_QTY}."
        items.append((s, qty))
    if not items and not e:
        e["_form"] = "Tick at least one part to order."
    d = _date(f.get("promised_date"))
    if d is None or d < today:
        e["promised_date"] = "Enter an expected delivery date, today or later."
    return {"promised_date": d, "items": items}, e

def validate_po(f, supplier_ids, today=None):
    today = today or date.today()
    e = {}
    sid, od, pd = _int(f.get("supplier_id")), _date(f.get("order_date")), _date(f.get("promised_date"))
    if sid not in supplier_ids:
        e["supplier_id"] = "Choose a supplier from the list."
    if od is None:
        e["order_date"] = "Enter a valid order date."
    elif od > today:
        e["order_date"] = "Order date cannot be in the future."
    if pd is None:
        e["promised_date"] = "Enter the promised delivery date."
    elif od and pd < od:
        e["promised_date"] = "Promised date cannot be before the order date."
    return {"supplier_id": sid, "order_date": od, "promised_date": pd}, e


def validate_po_item(f, component_ids):
    e = {}
    cid, qty = _int(f.get("component_id")), _int(f.get("quantity"))
    if cid not in component_ids:
        e["component_id"] = "Choose a part."
    if qty is None or not 1 <= qty <= MAX_QTY:
        e["quantity"] = f"Quantity must be a whole number from 1 to {MAX_QTY}."
    return {"component_id": cid, "quantity": qty}, e


def validate_delivery(f, order_date, n_items, location_ids, today=None):
    today = today or date.today()
    e = {}
    d = _date(f.get("delivered_date") or today.isoformat())
    if n_items == 0:
        e["delivered_date"] = "Add at least one item before marking the order delivered."
    elif d is None:
        e["delivered_date"] = "Enter a valid delivery date."
    elif d < order_date:
        e["delivered_date"] = "Delivery date cannot be before the order date."
    elif d > today:
        e["delivered_date"] = "Delivery date cannot be in the future."
    lid = _int(f.get("location_id"))
    if lid not in location_ids:
        e["location_id"] = "Choose where the parts are stored."
    return {"delivered_date": d, "location_id": lid}, e


def validate_search(q):
    q = " ".join((q or "").split())
    if len(q) > 100:
        return q[:100], {"q": "Search text is limited to 100 characters."}
    return q, {}


# --------------------------------------------------------------- layer 3 -> UI
CONSTRAINT_MESSAGES = {
    "uq_component_part_number": ("part_number", "A component with this part number already exists."),
    "uq_location_name": ("name", "A location with this name already exists."),
    "uq_sm_reverses": ("_form", "That entry has already been undone."),
    "APP_USER.username": ("username", "That username is already taken."),
    "chk_username_format": ("username", "Username format is not allowed by the database."),
    "chk_price_pos": ("unit_price", "Price must be greater than zero."),
    "chk_reorder_nonneg": ("reorder_level", "Reorder level cannot be negative."),
    "chk_part_number_format": ("part_number", "Part number format is not allowed by the database."),
    "chk_category": ("category", "Category is not one of the allowed values."),
    "chk_supplier_email": ("email", "Enter a valid e-mail address."),
    "chk_supplier_phone": ("phone", "Phone must be 7–20 digits; '+', spaces and '-' allowed."),
    "chk_po_dates": ("promised_date", "Promised date cannot be before the order date."),
    "chk_po_delivered": ("delivered_date", "Delivery date cannot be before the order date."),
    "chk_po_status_delivered": ("delivered_date", "A delivered order must have a delivery date."),
    "chk_poi_qty": ("quantity", "Quantity must be greater than zero."),
    "chk_sm_qty": ("qty", "Quantity must be greater than zero."),
    "fk_sm_component": ("component_id", "That component no longer exists."),
    "fk_poi_component": ("component_id", "That component no longer exists."),
}


def db_error_message(err):
    """Translate a mysql.connector error into (field, plain message)."""
    msg = getattr(err, "msg", str(err))
    for name, (field, text) in CONSTRAINT_MESSAGES.items():
        if f"'{name}'".lower() in msg.lower() or f".{name}'" in msg or f"`{name}`" in msg:
            return field, text
    return None, "The database rejected this change. Please check the values and try again."
