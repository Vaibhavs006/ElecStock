"""Demand forecasting: 3-month moving average, simple exponential smoothing,
and a walk-forward MAE backtest comparing both against actual usage.

The moving average for the *next* month is also computed in MySQL by
sp_forecast_component; this module gives the Python-side comparison.
"""
from datetime import date

from db import query

SEASONAL_FACTOR = 1.3
ALPHA = 0.5


def monthly_usage(component_id):
    """List of (month_date, qty) for every month in the data range, zero-filled."""
    rows = query(
        "SELECT DATE_FORMAT(moved_on,'%Y-%m-01') AS m, SUM(qty) AS q FROM STOCK_MOVEMENT "
        "WHERE component_id=%s AND type='OUT' AND status='OK' GROUP BY m ORDER BY m",
        (component_id,),
    )
    rng = query("SELECT MIN(moved_on) lo, MAX(moved_on) hi FROM STOCK_MOVEMENT", one=True)
    if not rng or not rng["lo"]:
        return []
    have = {r["m"]: float(r["q"]) for r in rows}
    out, y, m = [], rng["lo"].year, rng["lo"].month
    while (y, m) <= (rng["hi"].year, rng["hi"].month):
        key = f"{y:04d}-{m:02d}-01"
        out.append((date(y, m, 1), have.get(key, 0.0)))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def next_month(d):
    return date(d.year + 1, 1, 1) if d.month == 12 else date(d.year, d.month + 1, 1)


def is_spike_month(month, deadlines):
    """True if any deadline lies within 14 days of this month (same rule as the SP)."""
    from datetime import timedelta
    start = month - timedelta(days=14)
    end = next_month(month) - timedelta(days=1) + timedelta(days=14)
    return any(start <= d <= end for d in deadlines)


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


def forecast_component(component_id, deadlines):
    series = monthly_usage(component_id)
    months = [m for m, _ in series]
    actual = [q for _, q in series]
    spikes = [is_spike_month(m, deadlines) for m in months + [next_month(months[-1])]] if months else []

    def seasonal(fc):
        return [None if v is None else round(v * (SEASONAL_FACTOR if s else 1), 1) for v, s in zip(fc, spikes)]

    ma = seasonal(moving_average(actual))
    es = seasonal(exp_smoothing(actual))
    return {
        "labels": [m.strftime("%b %Y") for m in months] + ([next_month(months[-1]).strftime("%b %Y")] if months else []),
        "actual": actual + [None],
        "ma": ma,
        "es": es,
        "spikes": spikes,
        "ma_next": ma[-1] if ma else None,
        "es_next": es[-1] if es else None,
        "next_spike": spikes[-1] if spikes else False,
        "ma_mae": mae(actual, ma[:-1]),
        "es_mae": mae(actual, es[:-1]),
    }
