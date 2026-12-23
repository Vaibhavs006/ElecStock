"""The "Show the SQL" switch: records what each page asks the databases, and explains it.

Nothing is recorded unless the switch is on. Definitions of views, triggers and
the procedure are read from schema.sql, so what is shown is what was installed.
"""
import os
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar

from markupsafe import Markup, escape
from pymongo import monitoring

_trace = ContextVar("sql_trace", default=None)       # the list for this request, or None when off
_shared = ContextVar("sql_shared", default=False)    # True for lookups every page makes (alerts, photos)

SCHEMA = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql"), encoding="utf-8").read()
VIEWS = {m[1]: m[0] for m in re.finditer(r"CREATE VIEW (\w+) AS\n.*?;\n", SCHEMA, re.S)}
PROCEDURES = {m[1]: m[0].replace("$$", ";") for m in re.finditer(r"CREATE PROCEDURE (\w+)\(.*?\nEND\$\$", SCHEMA, re.S)}
TRIGGERS = {m[1]: {"when": m[2], "event": m[3], "table": m[4], "code": m[0].replace("$$", ";")} for m in re.finditer(
    r"CREATE TRIGGER (\w+)\n(BEFORE|AFTER) (\w+) ON (\w+)\n.*?\nEND\$\$", SCHEMA, re.S)}


def start():
    _trace.set([])


def stop():
    entries = _trace.get()
    _trace.set(None)
    return entries or []


def entries():
    return _trace.get() or []


def is_on():
    return _trace.get() is not None


@contextmanager
def shared():
    """Marks queries that run on every page, so they can be listed apart."""
    token = _shared.set(True)
    try:
        yield
    finally:
        _shared.reset(token)


def _show(value):
    """A parameter as text. Password hashes and binary data are never shown."""
    if isinstance(value, str) and value.startswith(("scrypt:", "pbkdf2:")):
        return "(hidden password hash)"
    if isinstance(value, (bytes, bytearray)):
        return "(binary data)"
    return "NULL" if value is None else str(value) if isinstance(value, (int, float)) else f"'{value}'"


def add(kind, text, params=(), rows=None, ms=0.0, error=None):
    log = _trace.get()
    if log is None:
        return None
    log.append({"kind": kind, "text": text, "params": [_show(p) for p in params], "rows": rows, "ms": ms,
                "error": error, "shared": _shared.get()})
    return log[-1]


class TracedCursor:
    """Wraps a MySQL cursor and records each statement. Everything else passes straight through."""

    def __init__(self, cur):
        self._cur, self._last, self.wrote = cur, None, False

    def __getattr__(self, name):
        return getattr(self._cur, name)

    def _run(self, call, text, params):
        began, error = time.perf_counter(), None
        try:
            return call()
        except Exception as e:
            error = getattr(e, "msg", str(e))
            raise
        finally:
            write = bool(re.match(r"\s*(INSERT|UPDATE|DELETE)", text))
            self.wrote |= write
            self._last = add("sql", text, params, self._cur.rowcount if write and not error else None,
                             (time.perf_counter() - began) * 1000, error)

    def execute(self, sql, params=()):
        return self._run(lambda: self._cur.execute(sql, params), sql, params or ())

    def executemany(self, sql, seq):
        seq = list(seq)
        return self._run(lambda: self._cur.executemany(sql, seq), sql, [p for row in seq for p in row])

    def callproc(self, name, args=()):
        self.wrote = True
        return self._run(lambda: self._cur.callproc(name, args), f"CALL {name}({', '.join(['%s'] * len(args))})", args)

    def fetchall(self):
        rows = self._cur.fetchall()
        if self._last:
            self._last["rows"] = len(rows)
        return rows

    def fetchone(self):
        row = self._cur.fetchone()
        if self._last:
            self._last["rows"] = int(row is not None)
        return row


class MongoTrace(monitoring.CommandListener):
    """Records MongoDB reads in the form you would type in mongosh."""

    def __init__(self):
        self._open = {}

    def started(self, event):
        if _trace.get() is None or event.command_name not in ("find", "update", "delete"):
            return
        c = event.command
        if event.command_name == "find":
            args = str(dict(c.get("filter", {})))
            if c.get("projection"):
                args += ", " + str(dict(c["projection"]))
            text = f"db.{c['find']}.find({args})"
            if c.get("sort"):
                text += f"\n  .sort({dict(c['sort'])})"
            if c.get("limit"):
                text += f"\n  .limit({c['limit']})"
        elif event.command_name == "update":
            text = f"db.{c['update']}.replaceOne({dict(c['updates'][0]['q'])}, {{ v: …, jpeg: (binary data) }}, {{ upsert: true }})"
        else:
            text = f"db.{c['delete']}.deleteOne({dict(c['deletes'][0]['q'])})"
        self._open[event.request_id] = add("mongo", text)

    def succeeded(self, event):
        entry = self._open.pop(event.request_id, None)
        if entry:
            entry["ms"] = event.duration_micros / 1000
            batch = event.reply.get("cursor", {}).get("firstBatch")
            entry["rows"] = len(batch) if batch is not None else event.reply.get("n")

    def failed(self, event):
        entry = self._open.pop(event.request_id, None)
        if entry:
            entry["error"] = "MongoDB did not answer"


# ------------------------------------------------------------------ turning it into something readable
BREAK = r"(?:LEFT JOIN|INNER JOIN|JOIN|FROM|WHERE|GROUP BY|HAVING|ORDER BY|LIMIT|VALUES|SET|ON DUPLICATE KEY UPDATE)"
KEYWORDS = (r"SELECT|INSERT|INTO|UPDATE|DELETE|FROM|WHERE|LEFT|INNER|JOIN|ON|USING|GROUP|ORDER|BY|HAVING|LIMIT|OFFSET|VALUES|SET|AS|AND|OR|NOT|"
            r"NULL|IS|IN|LIKE|BETWEEN|EXISTS|CASE|WHEN|THEN|ELSE|END|DISTINCT|DUPLICATE|KEY|CALL|COMMIT|ROLLBACK|SAVEPOINT|TO|FOR|SHARE|"
            r"CREATE|VIEW|TRIGGER|PROCEDURE|BEFORE|AFTER|EACH|ROW|BEGIN|DECLARE|IF|INT|DATE|DECIMAL|BOOLEAN|DEFAULT|WITH|RECURSIVE|UNION|ALL|"
            r"OVER|PARTITION|WINDOW|ROWS|PRECEDING|INTERVAL|DAY|MONTH|MINUTE|DESC|ASC|TRUE|FALSE|CROSS|INOUT|OUT")
TOKEN = re.compile(rf"(?P<com>--[^\n]*)|(?P<str>'[^']*')|(?P<par>%s)|(?P<fn>\b(?:SUM|COUNT|AVG|MIN|MAX|COALESCE|ROUND|DATEDIFF|DATE_ADD|DATE_SUB|"
                   rf"LAST_DAY|DATE_FORMAT|CURDATE|NOW|YEAR|MONTH|CONCAT|LEAST|GREATEST|ROW_NUMBER|ABS|CAST|GET_LOCK)(?=\())|"
                   rf"(?P<obj>\b(?:v_\w+|sp_\w+|trg_\w+|[A-Z]+_[A-Z_]+|COMPONENT|SUPPLIER|PROJECT|FORECAST|LOCATION)\b)|(?P<kw>\b(?:{KEYWORDS})\b)")


def layout(sql):
    """Puts each main clause on its own line; brackets are left alone."""
    sql, out, depth, i = " ".join(sql.split()), "", 0, 0
    while i < len(sql):
        ch = sql[i]
        depth += (ch == "(") - (ch == ")")
        m = re.match(rf" ({BREAK})\b", sql[i:]) if ch == " " and depth == 0 else None
        if m and not sql.startswith(("SET ", "DELETE ")) and not (m[1] == "UPDATE"):
            out += "\n" + m[1]
            i += m.end()
        else:
            out += ch
            i += 1
    return out


def colour(sql):
    out, at = [], 0
    for m in TOKEN.finditer(sql):
        out.append(escape(sql[at:m.start()]))
        out.append(Markup('<i class="{}">{}</i>').format(m.lastgroup, m[0]))
        at = m.end()
    return Markup("").join(out + [escape(sql[at:])])


# What each piece of database code is for, in one sentence.
NOTES = {
    "v_current_stock": "Stock is never stored. This adds up every accepted IN and takes away every accepted OUT.",
    "v_location_stock": "The same sum, split by location.",
    "v_low_stock": "Built on v_current_stock: parts at or below their reorder level.",
    "v_demand": "Real use only: leaves out rejected, transferred and undone entries.",
    "v_component_price": "The lowest current supplier price of each part, used for cost estimates.",
    "v_supplier_reliability": "Average days between the promised and the actual delivery.",
    "sp_forecast_component": "Averages the last 3 complete months, raises deadline months by a learned factor, and saves the result.",
    "trg_stock_before_insert": "Locks the part, adds up its stock, and marks the entry REJECTED if there is not enough.",
    "trg_stock_after_insert": "Writes who took or added what to AUDIT_LOG. The app itself is not allowed to write there.",
    "trg_user_after_update": "Logs when an account is locked or unlocked. Passwords are never logged.",
}


def note(name):
    if name in NOTES:
        return NOTES[name]
    t = TRIGGERS.get(name)
    return f"Writes every {t['event'].lower()} on {t['table']} to AUDIT_LOG." if t else ""


# Ideas worth pointing out, found in the statements that really ran.
CONCEPTS = (
    ("Subquery", r"\(\s*SELECT\b", "a query inside another query"),
    ("LEFT JOIN", r"\bLEFT JOIN\b", "keeps rows that have no match on the other side"),
    ("JOIN", r"(?<!LEFT )\bJOIN\b", "combines tables through their keys"),
    ("GROUP BY", r"\bGROUP BY\b", "one result row per group, with SUM, COUNT and so on"),
    ("Upsert", r"\bON DUPLICATE KEY UPDATE\b", "adds the row, or updates it if the key exists"),
    ("Row lock", r"\bFOR (?:SHARE|UPDATE)\b", "makes other sessions wait their turn"),
    ("Pagination", r"\bOFFSET\b", "fetches one page of rows, not all of them"),
    ("Savepoint", r"\bSAVEPOINT\b", "a point inside a transaction to roll back to"),
    ("Parameterized", r"%s", "values travel apart from the SQL, which stops SQL injection"),
)


def concepts(entries, code):
    text = "\n".join(e["text"] for e in entries if e["kind"] == "sql")
    kinds = {kind for kind, *_ in code}
    out = [("Transaction", "all of it is saved, or none of it")] if any(e.get("tx") for e in entries) else []
    out += [(k, why) for k, why in (("Trigger", "code the database runs by itself on a change"),
                                    ("Procedure", "code stored and run inside the database"),
                                    ("View", "a saved query used like a table")) if k in kinds]
    out += [(name, why) for name, pattern, why in CONCEPTS if re.search(pattern, text)]
    if any(e["kind"] == "mongo" for e in entries):
        out.append(("NoSQL", "documents from MongoDB, joined to MySQL by part number"))
    return out


def _mark_transactions(log):
    """Flags the statements between opening a connection to write and its COMMIT or ROLLBACK."""
    start = None
    for i, e in enumerate(log):
        if e["text"].startswith("SET @app_user_id"):
            start = i
        elif e["text"] in ("COMMIT", "ROLLBACK") and start is not None:
            for x in log[start:i + 1]:
                x["tx"] = True
            start = None


def _views_in(text, found):
    for name in re.findall(r"\bv_\w+", text):
        if name in VIEWS and name not in found:
            found.append(name)
            _views_in(VIEWS[name].split("\n", 1)[1], found)


def _triggers_fired(entry):
    m = re.match(r"\s*(INSERT|UPDATE|DELETE)(?: INTO| FROM)? (\w+)", entry["text"])
    if not m or entry["error"] or not entry["rows"] or entry["rows"] < 1:
        return []
    event = m[1]
    if "ON DUPLICATE KEY UPDATE" in entry["text"] and entry["rows"] == 2:  # MySQL reports 2 when it updated instead
        event = "UPDATE"
    return [n for n, t in TRIGGERS.items() if t["table"] == m[2] and t["event"] == event]


def explain(log):
    """Splits a recorded request into page queries, every-page queries and the database code behind them."""
    page, menu, views, triggers, procs = [], [], [], [], []
    _mark_transactions([e for e in log if not e["shared"]])
    for e in log:
        if e["shared"]:
            e["fired"] = []
            menu.append(e)
            continue
        _views_in(e["text"], views)
        procs += [p for p in re.findall(r"CALL (\w+)", e["text"]) if p in PROCEDURES and p not in procs]
        e["fired"] = _triggers_fired(e) if e["kind"] == "sql" else []
        triggers += [t for t in e["fired"] if t not in triggers]
        page.append(e)
    code = [("Trigger", t, colour(TRIGGERS[t]["code"]), note(t)) for t in triggers]
    code += [("Procedure", p, colour(PROCEDURES[p]), note(p)) for p in procs]
    code += [("View", v, colour(VIEWS[v]), note(v)) for v in views]
    return {"page": _group(page), "menu": _group(menu), "count": len(log), "ms": sum(e["ms"] for e in log),
            "code": code, "concepts": concepts(page, code)}


def _group(log):
    """The same statement run many times (one per part, say) is shown once with a count."""
    times = {}
    for e in log:
        times[e["text"]] = times.get(e["text"], 0) + 1
    out, seen = [], set()
    for e in log:
        n = times[e["text"]]
        if n > 6 and e["text"] in seen:
            continue
        seen.add(e["text"])
        out.append(dict(e, times=n if n > 6 else 1, html=colour(layout(e["text"]) if e["kind"] == "sql" else e["text"]),
                        params=e["params"][:12] + (["…"] if len(e["params"]) > 12 else [])))
    return out
