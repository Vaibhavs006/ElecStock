"""MySQL and MongoDB connection helpers.

All SQL in this project goes through `query()` / `execute()`, which use
mysql-connector's parameterized execution (%s placeholders). Values are never
concatenated into the SQL string, so it is Dynamic SQL without injection risk.
"""
import os
from contextlib import contextmanager

import mysql.connector
from mysql.connector import errorcode
from pymongo import MongoClient

import sqlview

MYSQL_CFG = dict(
    host=os.getenv("MYSQL_HOST", "127.0.0.1"),
    port=int(os.getenv("MYSQL_PORT", "3307")),
    user=os.getenv("MYSQL_USER", "elec_web"),
    password=os.getenv("MYSQL_PASSWORD", "elec_web_pass"),
    database=os.getenv("MYSQL_DB", "inventory_db"),
)
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "inventory_specs")


def get_conn(user_id=None):
    conn = mysql.connector.connect(**MYSQL_CFG)
    if user_id is not None:
        cur = conn.cursor()
        cur = sqlview.TracedCursor(cur) if sqlview.is_on() else cur
        # session variable read by the AUDIT_LOG triggers
        cur.execute("SET @app_user_id = %s", (user_id,))
        cur.close()
    return conn


@contextmanager
def cursor(user_id=None, dictionary=True):
    conn = get_conn(user_id)
    cur = conn.cursor(dictionary=dictionary)
    if sqlview.is_on():
        cur = sqlview.TracedCursor(cur)
    try:
        yield cur
        conn.commit()
        if getattr(cur, "wrote", False):
            sqlview.add("sql", "COMMIT")
    except Exception:
        conn.rollback()
        if getattr(cur, "wrote", False):
            sqlview.add("sql", "ROLLBACK")
        raise
    finally:
        cur.close()
        conn.close()


def query(sql, params=(), one=False, user_id=None):
    with cursor(user_id) as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def execute(sql, params=(), user_id=None):
    """Run an INSERT/UPDATE; returns lastrowid."""
    with cursor(user_id) as cur:
        cur.execute(sql, params)
        return cur.lastrowid


def transaction(fn, user_id=None, retries=3):
    """Run fn(cursor) as ONE transaction: everything it writes is saved, or nothing is.

    If InnoDB picks this transaction as a deadlock victim it has already been
    rolled back, so it is safe to run again.
    """
    for attempt in range(retries):
        try:
            with cursor(user_id) as cur:
                return fn(cur)
        except mysql.connector.Error as e:
            if e.errno != errorcode.ER_LOCK_DEADLOCK or attempt == retries - 1:
                raise


def call_proc(name, args, user_id=None, session_vars=None):
    with cursor(user_id) as cur:
        for var, val in (session_vars or {}).items():
            cur.execute(f"SET @{var} = %s", (val,))  # var names are code constants, not user input
        cur.callproc(name, args)
        out = [r.fetchall() for r in cur.stored_results()]
        if session_vars:
            for var in session_vars:
                cur.execute(f"SET @{var} = NULL")
    return out[0] if out else []


_mongo = None


def mongo():
    global _mongo
    if _mongo is None:
        _mongo = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000, event_listeners=[sqlview.MongoTrace()])
    return _mongo[MONGO_DB]
