"""Seed MySQL with users, components, suppliers, projects, POs and 12 months of
stock history (Dec 2025 - Nov 2026). Run AFTER `mysql ... < schema.sql`.

Movements are inserted in chronological order, one row at a time, so the
BEFORE INSERT trigger evaluates each OUT against the true running stock.
"""
import os
import random
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

# seeding needs the schema owner; the web app itself uses the restricted elec_web account
os.environ.setdefault("MYSQL_USER", "inv")
os.environ.setdefault("MYSQL_PASSWORD", "inv_pass")

from db import get_conn

random.seed(42)

USERS = [("admin", "ADMIN", "admin123"), ("member", "MEMBER", "member123"), ("riya", "MEMBER", "riya123")]

# part_number, name, category, reorder_level, base monthly OUT usage
COMPONENTS = [
    ("RES-10K-0805", "10k Ohm Resistor 0805 1%", "Resistor", 400, 300),
    ("RES-220R-TH", "220 Ohm Resistor Through-hole 1/4W", "Resistor", 300, 220),
    ("RES-1K-0603", "1k Ohm Resistor 0603 1%", "Resistor", 350, 260),
    ("RES-4K7-TH", "4.7k Ohm Resistor Through-hole 1/4W", "Resistor", 200, 150),
    ("CAP-100N-0805", "100nF Ceramic Capacitor X7R 50V", "Capacitor", 400, 320),
    ("CAP-10U-ELEC", "10uF Electrolytic Capacitor 25V", "Capacitor", 120, 90),
    ("CAP-1U-0603", "1uF Ceramic Capacitor X5R 16V", "Capacitor", 200, 140),
    ("CAP-470U-ELEC", "470uF Electrolytic Capacitor 35V", "Capacitor", 40, 30),
    ("IC-ATMEGA328P", "ATmega328P Microcontroller DIP-28", "IC", 25, 18),
    ("IC-NE555", "NE555 Precision Timer DIP-8", "IC", 40, 30),
    ("IC-LM7805", "LM7805 5V Linear Regulator TO-220", "IC", 35, 25),
    ("IC-ESP32-WROOM", "ESP32-WROOM-32 WiFi/BT Module", "IC", 20, 14),
    ("IC-L293D", "L293D Dual H-Bridge Motor Driver DIP-16", "IC", 15, 10),
    ("LED-RED-5MM", "Red LED 5mm Diffused", "LED", 250, 180),
    ("LED-GRN-5MM", "Green LED 5mm Diffused", "LED", 200, 150),
    ("LED-WS2812B", "WS2812B Addressable RGB LED", "LED", 100, 70),
    ("TR-2N2222", "2N2222 NPN Transistor TO-92", "Transistor", 80, 60),
    ("TR-IRFZ44N", "IRFZ44N N-Channel MOSFET TO-220", "Transistor", 25, 16),
]

# name, phone, email, delay profile (min,max days late; negative = early)
SUPPLIERS = [
    ("Element14 India", "+91-80-4000-1111", "orders@element14.example", (-2, 0)),
    ("Robu Electronics", "+91-20-6600-2222", "sales@robu.example", (0, 2)),
    ("Lamington Road Traders", "+91-22-2380-3333", "lrt@traders.example", (4, 9)),
    ("ShenZhen QuickParts", "+86-755-8888-4444", "export@qp.example", (8, 15)),
]

PROJECTS = [
    ("Line-Follower Robot Expo", "Robotics Club", date(2026, 3, 20)),
    ("Smart Agriculture IoT Demo", "IoT Lab", date(2026, 7, 15)),
    ("Final-Year Capstone Showcase", "ECE Final Year", date(2026, 12, 10)),
]

START = date(2025, 12, 1)
END = date(2026, 11, 25)
MONTHS = [date(2025 + (11 + i) // 12, (11 + i) % 12 + 1, 1) for i in range(12)]  # Dec25..Nov26


def month_end(m):
    nxt = date(m.year + m.month // 12, m.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def spike_factor(m):
    """Higher usage in the deadline month and the month before it."""
    for _, _, d in PROJECTS:
        dm = date(d.year, d.month, 1)
        prev = date(dm.year - (dm.month == 1), (dm.month - 2) % 12 + 1, 1)
        if m == dm or m == prev:
            return random.uniform(1.7, 2.1), d
    return random.uniform(0.85, 1.15), None


def main():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SET @app_user_id = NULL")

    cur.executemany(
        "INSERT INTO APP_USER(username, role, password_hash) VALUES (%s,%s,%s)",
        [(u, r, generate_password_hash(p)) for u, r, p in USERS],
    )
    cur.execute("SELECT user_id FROM APP_USER WHERE username='admin'")
    admin_id = cur.fetchone()[0]
    cur.execute("SELECT user_id FROM APP_USER")
    user_ids = [r[0] for r in cur.fetchall()]
    cur.execute("SET @app_user_id = %s", (admin_id,))

    comp_ids = {}
    for pn, name, cat, rl, _ in COMPONENTS:
        cur.execute(
            "INSERT INTO COMPONENT(part_number,name,category,reorder_level) VALUES (%s,%s,%s,%s)",
            (pn, name, cat, rl),
        )
        comp_ids[pn] = cur.lastrowid

    sup_ids = []
    for name, phone, email, _ in SUPPLIERS:
        cur.execute("INSERT INTO SUPPLIER(name,phone,email) VALUES (%s,%s,%s)", (name, phone, email))
        sup_ids.append(cur.lastrowid)

    # each component offered by 2 suppliers with slightly different prices
    base_price = {"Resistor": 0.4, "Capacitor": 1.5, "IC": 90, "LED": 3, "Transistor": 8}
    comp_sup = {}
    for i, (pn, _, cat, _, _) in enumerate(COMPONENTS):
        sups = random.sample(range(len(sup_ids)), 2)
        comp_sup[pn] = sups
        for s in sups:
            price = round(base_price[cat] * random.uniform(0.8, 1.4) * (3 if pn == "IC-ESP32-WROOM" else 1), 2)
            cur.execute(
                "INSERT INTO COMPONENT_SUPPLIER(component_id,supplier_id,unit_price) VALUES (%s,%s,%s)",
                (comp_ids[pn], sup_ids[s], price),
            )

    cur.execute("INSERT INTO LOCATION(name) VALUES ('Electronics Lab')")  # schema.sql already adds Main Store

    proj_ids = []
    for name, team, d in PROJECTS:
        cur.execute("INSERT INTO PROJECT(name,team,deadline_date) VALUES (%s,%s,%s)", (name, team, d))
        proj_ids.append(cur.lastrowid)

    # ---- build all movements in memory, then insert chronologically ----
    events = []  # (date, sort_key, kind, payload)
    for pn, _, _, rl, base in COMPONENTS:
        cid = comp_ids[pn]
        # opening balance
        events.append((START, 0, "IN", dict(cid=cid, qty=int(base * 2.5), po=None)))
        for m in MONTHS:
            f, deadline = spike_factor(m)
            total = int(base * f)
            n = random.randint(3, 6)
            cuts = sorted(random.sample(range(1, total), n - 1)) if total > n else []
            parts = [b - a for a, b in zip([0] + cuts, cuts + [total])] or [total]
            last_day = min(month_end(m), END)
            for q in parts:
                d = m + timedelta(days=random.randint(0, (last_day - m).days))
                proj = None
                if deadline:
                    proj = proj_ids[[p[2] for p in PROJECTS].index(deadline)]
                elif random.random() < 0.3:
                    proj = random.choice(proj_ids)
                events.append((d, 2, "OUT", dict(cid=cid, qty=max(q, 1), proj=proj)))

    # purchase orders: every component restocked roughly every 2 months
    po_plan = {}  # (supplier_idx, order_date) -> list of (pn, qty)
    for pn, _, _, _, base in COMPONENTS:
        offset = random.randint(0, 1)
        for i, m in enumerate(MONTHS):
            if (i + offset) % 2 == 0:
                s = random.choice(comp_sup[pn])
                od = m + timedelta(days=random.choice([2, 5, 9]))
                # look ahead: bigger restock before spike months
                f_next = 2.0 if any(abs((p[2] - od).days) < 75 and p[2] > od for p in PROJECTS) else 1.0
                po_plan.setdefault((s, od), []).append((pn, int(base * 2.2 * f_next)))

    open_pos = []
    for (s, od), items in sorted(po_plan.items(), key=lambda x: x[0][1]):
        promised = od + timedelta(days=7)
        lo, hi = SUPPLIERS[s][3]
        delivered = promised + timedelta(days=random.randint(lo, hi))
        if delivered > END:
            delivered = None
        cur.execute(
            "INSERT INTO PURCHASE_ORDER(supplier_id,order_date,promised_date,delivered_date,status) "
            "VALUES (%s,%s,%s,%s,%s)",
            (sup_ids[s], od, promised, delivered, "DELIVERED" if delivered else "OPEN"),
        )
        po_id = cur.lastrowid
        for pn, qty in items:
            cur.execute(
                "INSERT INTO PO_ITEM(po_id,component_id,quantity) VALUES (%s,%s,%s)",
                (po_id, comp_ids[pn], qty),
            )
            if delivered:
                events.append((delivered, 1, "IN", dict(cid=comp_ids[pn], qty=qty, po=po_id)))
        if not delivered:
            open_pos.append(po_id)

    # deliberate over-issues baked into history (trigger will mark them REJECTED)
    for pn, d in [("IC-ESP32-WROOM", date(2026, 2, 27)), ("CAP-470U-ELEC", date(2026, 6, 30)),
                  ("IC-ATMEGA328P", date(2026, 7, 10)), ("LED-WS2812B", date(2026, 11, 3))]:
        events.append((d, 3, "OUT", dict(cid=comp_ids[pn], qty=5000, proj=None)))

    events.sort(key=lambda e: (e[0], e[1]))
    for d, _, kind, p in events:
        uid = random.choice(user_ids)
        cur.execute(
            "INSERT INTO STOCK_MOVEMENT(component_id,po_id,project_id,type,qty,moved_on,recorded_by) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (p["cid"], p.get("po"), p.get("proj"), kind, p["qty"], d, uid),
        )

    # capstone build-out in late November leaves a few parts below reorder level
    for pn in ["IC-ESP32-WROOM", "CAP-10U-ELEC", "LED-RED-5MM"]:
        cur.execute("SELECT on_hand, reorder_level FROM v_current_stock WHERE part_number=%s", (pn,))
        on_hand, rl = cur.fetchone()
        qty = int(on_hand) - int(rl * 0.6)
        if qty > 0:
            cur.execute(
                "INSERT INTO STOCK_MOVEMENT(component_id,project_id,type,qty,moved_on,recorded_by) "
                "VALUES (%s,%s,'OUT',%s,%s,%s)", (comp_ids[pn], proj_ids[2], qty, date(2026, 11, 24), admin_id))

    conn.commit()

    # ---- report ----
    print("Row counts:")
    for t in ["APP_USER", "COMPONENT", "SUPPLIER", "COMPONENT_SUPPLIER", "PROJECT", "PURCHASE_ORDER",
              "PO_ITEM", "STOCK_MOVEMENT", "AUDIT_LOG"]:
        cur.execute(f"SELECT COUNT(*) FROM {t}")  # table names are constants
        print(f"  {t:20s} {cur.fetchone()[0]}")
    cur.execute("SELECT status, COUNT(*) FROM STOCK_MOVEMENT GROUP BY status")
    print("  movement status:", dict(cur.fetchall()))
    cur.execute("SELECT part_number, on_hand, reorder_level FROM v_current_stock LIMIT 4")
    print("Sample v_current_stock:", cur.fetchall())
    cur.execute("SELECT part_number, on_hand, reorder_level FROM v_low_stock")
    print("Low stock:", cur.fetchall())
    cur.execute("SELECT name, delivered_orders, avg_delay_days FROM v_supplier_reliability")
    print("Supplier reliability:", cur.fetchall())
    print("Open POs:", open_pos)
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
