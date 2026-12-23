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
