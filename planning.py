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


