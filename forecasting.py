"""Demand forecasting: 3-month moving average (MA), simple exponential smoothing
(ES), and a walk-forward MAE backtest comparing both against actual usage.

The MA forecast is also computed in MySQL by sp_forecast_component. Both follow
the same rules (test_db.py checks that they agree):
  * only complete months are used; the current month is still being used up
  * transfers and undone issues are not demand (view v_demand)
  * a month is seasonal if a deadline falls in it, or up to 14 days after it ends
  * the seasonal factor is learned from past seasonal months
"""
from datetime import date, timedelta
from statistics import median

from db import query

DEFAULT_FACTOR = 1.3    # used until MIN_SEASONAL_MONTHS past seasonal months exist
MIN_SEASONAL_MONTHS = 2
FACTOR_RANGE = (1.0, 3.0)
ALPHA = 0.5


def next_month(d):
    return date(d.year + 1, 1, 1) if d.month == 12 else date(d.year, d.month + 1, 1)


def is_spike_month(month, deadlines):
    """True if a deadline falls in this month or up to 14 days after it ends (same rule as the SP)."""
    end = next_month(month) - timedelta(days=1) + timedelta(days=14)
    return any(month <= d <= end for d in deadlines)


def moving_average(values, window=3):
    """Forecast for position i uses values[i-window:i]; None until enough history."""
    return [None if i < window else sum(values[i - window:i]) / window for i in range(len(values) + 1)]


def exp_smoothing(values, alpha=ALPHA):
    """Simple exponential smoothing; forecast[i] predicts values[i]."""
    if not values:
        return [None]
    f = [None, values[0]]
    s = values[0]
    for v in values[1:]:
        s = alpha * v + (1 - alpha) * s
        f.append(s)
    return f


def mae(actual, predicted):
    pairs = [(a, p) for a, p in zip(actual, predicted) if p is not None]
    return round(sum(abs(a - p) for a, p in pairs) / len(pairs), 2) if pairs else None


def learned_factors(usage, bases, spikes):
    """factor[i] for month i, learned only from seasonal months BEFORE i.

    It is the median of actual / unadjusted forecast over all components, so one
    component with an unusual month cannot distort it.
    """
    factors, ratios, seen = [], [], 0
    n_complete = len(spikes) and len(next(iter(usage.values()), []))
    for i in range(len(spikes)):
        if seen >= MIN_SEASONAL_MONTHS:
            factors.append(round(min(FACTOR_RANGE[1], max(FACTOR_RANGE[0], median(ratios))), 2))
        else:
            factors.append(DEFAULT_FACTOR)
        if spikes[i] and i < n_complete:
            new = [usage[c][i] / bases[c][i] for c in usage if i >= 3 and bases[c][i]]
            ratios += new
            seen += bool(new)
    return factors


def forecast_all(today=None):
    """Forecast every component. Returns {component_id: {...series, next-month values, MAE}}."""
    today = today or date.today()
    comps = [r["component_id"] for r in query("SELECT component_id FROM COMPONENT")]
    rng = query("SELECT MIN(moved_on) lo, MAX(moved_on) hi FROM STOCK_MOVEMENT", one=True)
    deadlines = [r["deadline_date"] for r in query("SELECT deadline_date FROM PROJECT")]
    this_month = today.replace(day=1)
    months, future = [], []
    if rng["lo"]:
        m, target = rng["lo"].replace(day=1), next_month(rng["hi"].replace(day=1))
        while m <= target:
            (months if m < min(target, this_month) else future).append(m)
            m = next_month(m)
    index = {m: i for i, m in enumerate(months)}
    usage = {c: [0.0] * len(months) for c in comps}
    for r in query("SELECT component_id, YEAR(moved_on) y, MONTH(moved_on) m, SUM(qty) q FROM v_demand "
                   "GROUP BY component_id, YEAR(moved_on), MONTH(moved_on)"):
        i = index.get(date(r["y"], r["m"], 1))
        if i is not None:
            usage[r["component_id"]][i] = float(r["q"])

    spikes = [is_spike_month(m, deadlines) for m in months + future]

    def seasonal(method):
        # beyond the last complete month there is nothing new to learn from, so its value is carried forward
        base = {}
        for c in comps:
            f = method(usage[c])
            base[c] = f + [f[-1]] * (len(future) - 1) if future else []
        factors = learned_factors(usage, base, spikes)
        adjusted = {c: [None if v is None else round(v * (f if s else 1), 1)
                        for v, s, f in zip(base[c], spikes, factors)] for c in comps}
        return adjusted, factors[-1] if factors and spikes[-1] else None

    ma, ma_factor = seasonal(moving_average)
    es, es_factor = seasonal(exp_smoothing)
    last = lambda series: series[-1] if series else None
    return {c: {
        "labels": [m.strftime("%b %Y") for m in months + future],
        "month": last(future),
        "last_complete": last(months),
        "actual": usage[c] + [None] * len(future),
        "ma": ma[c], "es": es[c], "spikes": spikes,
        "ma_next": last(ma[c]), "es_next": last(es[c]),
        "ma_factor": ma_factor, "es_factor": es_factor,
        "next_spike": bool(last(spikes)),
        "ma_mae": mae(usage[c], ma[c]), "es_mae": mae(usage[c], es[c]),
    } for c in comps}
