"""Reorder suggestions and alerts, built from stock, open orders, forecasts and supplier history."""
from datetime import date, timedelta
from math import ceil

from db import query
from forecasting import forecast_all

LATE_PENALTY = 0.02  # each day a supplier is late on average counts like a 2% higher price
DEADLINE_ALERT_DAYS = 14


def ranked_offers():
    """{component: [supplier offers, best first]}. Best = lowest price after the late penalty."""
    offers = {}
    for o in query("SELECT cs.component_id, cs.supplier_id, cs.unit_price, r.name, r.avg_delay_days "
                   "FROM COMPONENT_SUPPLIER cs JOIN v_supplier_reliability r USING(supplier_id)"):
        o["score"] = float(o["unit_price"]) * (1 + LATE_PENALTY * max(float(o["avg_delay_days"] or 0), 0))
        offers.setdefault(o["component_id"], []).append(o)
    for ranked in offers.values():
        ranked.sort(key=lambda o: o["score"])
    return offers


def on_order():
    """{component: units in open orders}"""
    return {r["component_id"]: int(r["q"]) for r in query(
        "SELECT i.component_id, SUM(i.quantity) q FROM PO_ITEM i JOIN PURCHASE_ORDER po USING(po_id) "
        "WHERE po.status='OPEN' GROUP BY i.component_id")}


def project_parts(project_id):
    """The project's parts list: needed, already taken, still to take, and what has to be bought."""
    offers, coming = ranked_offers(), on_order()
    rows = query("SELECT pp.quantity AS need, s.*, pr.unit_price, "
                 "(SELECT COALESCE(SUM(d.qty),0) FROM v_demand d WHERE d.project_id=pp.project_id "
                 " AND d.component_id=pp.component_id) AS taken "
                 "FROM PROJECT_PART pp JOIN v_current_stock s USING(component_id) "
                 "LEFT JOIN v_component_price pr USING(component_id) WHERE pp.project_id=%s ORDER BY s.part_number", (project_id,))
    for r in rows:
        r["taken"], r["on_hand"] = int(r["taken"]), int(r["on_hand"])
        r["left"] = max(r["need"] - r["taken"], 0)
        r["coming"] = coming.get(r["component_id"], 0)
        r["short"] = max(r["left"] - r["on_hand"] - r["coming"], 0)
        r["supplier"] = next(iter(offers.get(r["component_id"], [])), None)
    return rows


def project_needs(today):
    """{component: (units still to take, project names)} for projects whose deadline has not passed."""
    needs = {}
    for r in query("SELECT pp.component_id, p.name, pp.quantity - COALESCE((SELECT SUM(d.qty) FROM v_demand d WHERE "
                   "d.project_id=pp.project_id AND d.component_id=pp.component_id),0) AS q "
                   "FROM PROJECT_PART pp JOIN PROJECT p USING(project_id) WHERE p.deadline_date >= %s", (today,)):
        if r["q"] > 0:
            total, names = needs.get(r["component_id"], (0, []))
            needs[r["component_id"]] = (total + int(r["q"]), names + [r["name"]])
    return needs


def runs_out(on_hand, monthly_use, today):
    """The day stock reaches zero at the forecast rate. None = no use expected; False = more than a year away."""
    if not monthly_use:
        return None
    days = int(float(on_hand) / (monthly_use / 30.4))
    return today + timedelta(days=days) if days <= 365 else False


def reorder_suggestions():
    """Parts to buy: stock plus open orders is at the reorder level, or will not cover what is needed.

    Needed = the larger of the forecast and the parts lists of upcoming projects.
    Quantity = needed + reorder level - (on hand + on order).
    """
    forecasts, offers, coming, projects = forecast_all(), ranked_offers(), on_order(), project_needs(date.today())
    out = []
    for s in query("SELECT * FROM v_current_stock ORDER BY part_number"):
        cid = s["component_id"]
        listed, names = projects.get(cid, (0, []))
        forecast = ceil(forecasts[cid]["ma_next"] or 0)
        demand = max(forecast, listed)
        available = int(s["on_hand"]) + coming.get(cid, 0)
        qty = demand + s["reorder_level"] - available
        low = available <= s["reorder_level"]
        if qty <= 0 or not (low or available < demand):
            continue
        ranked = offers.get(cid, [])
        reason = "Below reorder level" if low else f"Needed for {names[0]}" if listed > forecast else "Won't last the month"
        out.append(dict(s, on_order=coming.get(cid, 0), demand=demand, qty=qty, reason=reason,
                        supplier=ranked[0] if ranked else None, others=ranked[1:]))
    return out


def alerts(today):
    """What needs attention now, most urgent first."""
    out = []
    for r in query("SELECT po.po_id, s.name, po.promised_date FROM PURCHASE_ORDER po JOIN SUPPLIER s USING(supplier_id) "
                   "WHERE po.status='OPEN' AND po.promised_date < %s ORDER BY po.promised_date", (today,)):
        days = (today - r["promised_date"]).days
        out.append({"kind": "Late delivery", "level": "danger", "endpoint": "po_detail", "args": {"po_id": r["po_id"]},
                    "text": f"Order #{r['po_id']} from {r['name']} is {days} day{'s' * (days != 1)} late"})
    for r in query("SELECT component_id, part_number, on_hand, reorder_level FROM v_low_stock ORDER BY part_number"):
        out.append({"kind": "Low stock", "level": "warning", "endpoint": "component_detail",
                    "args": {"component_id": r["component_id"]},
                    "text": f"{r['part_number']}: {r['on_hand']} left, reorder level {r['reorder_level']}"})
    for r in query("SELECT name, deadline_date FROM PROJECT WHERE deadline_date BETWEEN %s AND %s ORDER BY deadline_date",
                   (today, today + timedelta(days=DEADLINE_ALERT_DAYS))):
        days = (r["deadline_date"] - today).days
        when = "today" if days == 0 else f"in {days} day{'s' * (days != 1)}"
        out.append({"kind": "Deadline", "level": "info", "endpoint": "projects", "args": {},
                    "text": f"{r['name']} is due {when}"})
    return out
