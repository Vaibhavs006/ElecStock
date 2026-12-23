"""Runs the demo copy of ElecStock for share.sh. Your own data is never opened.

Rebuilds the databases inventory_demo / inventory_specs_demo from the sample
data, gives the accounts new random passwords, and serves the app on this
computer only. share.sh then connects a public https address to it.
"""
import os
import re
import secrets
import subprocess
import sys

DEMO = {"MYSQL_DB": "inventory_demo", "MONGO_DB": "inventory_specs_demo"}
OWNER = ("inv", os.getenv("MYSQL_OWNER_PASSWORD", "inv_pass"))
os.environ.update(DEMO, FLASK_DEBUG="0", BEHIND_HTTPS="1")
os.environ.pop("SECRET_KEY", None)  # a new random key on every start

HERE = os.path.dirname(os.path.abspath(__file__))
WORDS = ("amber", "anode", "cedar", "comet", "coral", "delta", "ember", "fable", "flint", "grove", "harbor", "indigo",
         "juniper", "lagoon", "lumen", "maple", "meadow", "nickel", "orbit", "pebble", "quartz", "raven", "saffron",
         "signal", "tundra", "velvet", "willow", "zephyr")


def password():
    return "-".join(secrets.choice(WORDS) for _ in range(3)) + f"-{secrets.randbelow(9000) + 1000}"


def build():
    import mysql.connector
    from werkzeug.security import generate_password_hash
    for name in ("schema.sql", "security.sql"):
        sql = open(os.path.join(HERE, name), encoding="utf-8").read().replace("inventory_db", DEMO["MYSQL_DB"])
        if name == "security.sql":  # the accounts exist already; only add their rights on the demo copy
            sql = "\n".join(re.findall(r"^GRANT .*;$", sql, re.M))
        subprocess.run([os.getenv("MYSQL_CLIENT", "mysql"), f"-u{OWNER[0]}", f"-h{os.getenv('MYSQL_HOST', '127.0.0.1')}",
                        f"-P{os.getenv('MYSQL_PORT', '3307')}"], input=sql, text=True, check=True,
                       env={**os.environ, "MYSQL_PWD": OWNER[1]})
    env = {**os.environ, "MYSQL_USER": OWNER[0], "MYSQL_PASSWORD": OWNER[1]}
    for script, extra in (("seed.py", env), ("mongo_seed.py", os.environ)):
        subprocess.run([sys.executable, script], cwd=HERE, env=extra, check=True, stdout=subprocess.DEVNULL)
    logins = {u: password() for u in ("admin", "member")}
    db = mysql.connector.connect(host=os.getenv("MYSQL_HOST", "127.0.0.1"), port=int(os.getenv("MYSQL_PORT", "3307")),
                                 user=OWNER[0], password=OWNER[1], database=DEMO["MYSQL_DB"])
    cur = db.cursor()
    for user, pw in logins.items():
        cur.execute("UPDATE APP_USER SET password_hash=%s WHERE username=%s", (generate_password_hash(pw), user))
    # every other sample account keeps no usable password
    cur.execute("UPDATE APP_USER SET password_hash=%s WHERE username NOT IN ('admin','member')",
                (generate_password_hash(secrets.token_urlsafe(32)),))
    db.commit()
    db.close()
    return logins


if __name__ == "__main__":
    logins = build()
    for user, pw in logins.items():
        print(f"LOGIN {user} {pw}", flush=True)
    from waitress import serve

    from app import app
    serve(app, host="127.0.0.1", port=int(os.getenv("PORT", "5060")), threads=8, ident=None,
          # the tunnel runs on this computer and says that visitors used https
          trusted_proxy="127.0.0.1", trusted_proxy_count=1, trusted_proxy_headers={"x-forwarded-proto", "x-forwarded-for"})
