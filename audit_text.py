"""Turn the short codes the audit triggers write into plain sentences for the activity log."""
import re


def describe(table, action, parts, suppliers, places, projects):
    """parts, suppliers and places map id -> name. Text that is not recognised is returned unchanged."""
    part = lambda i: parts.get(int(i), f"part {i}")
    supplier = lambda i: suppliers.get(int(i), f"supplier {i}")

    if m := re.match(r"INSERT (IN|OUT) qty=(\d+) comp=(\d+) status=(\w+)(?: loc=(\d+))?(?: transfer=(\d+))?(?: undo=(\d+))?$", action):
        kind, qty, comp, status, loc, transfer, undo = m.groups()
        what = f"{int(qty):,} × {part(comp)}"
        where = places.get(int(loc)) if loc else None
        if status == "REJECTED":
            return f"Rejected: tried to {'move' if transfer else 'take out'} {what}" + (f" from {where}" if where else "")
        if undo:
            return f"Undid entry {undo}: {what} {'back in' if kind == 'IN' else 'taken back out'}"
        verb = ("Moved" if transfer else "Took out", "from") if kind == "OUT" else ("Received" if transfer else "Put in", "at" if transfer else "into")
        return f"{verb[0]} {what}" + (f" {verb[1]} {where}" if where else "")
    if table == "PURCHASE_ORDER":
        if m := re.match(r"INSERT supplier=(\d+)", action):
            return f"New order to {supplier(m[1])}"
        if m := re.match(r"UPDATE status OPEN->(\w+)", action):
            return {"DELIVERED": "Order delivered", "CANCELLED": "Order cancelled"}.get(m[1], action)
    if table == "COMPONENT_SUPPLIER":
        if m := re.match(r"INSERT comp=(\d+) supplier=(\d+) price=([\d.]+)", action):
            return f"{supplier(m[2])} sells {part(m[1])} for ₹{m[3]}"
        if m := re.match(r"UPDATE comp=(\d+) supplier=(\d+) price ([\d.]+)->([\d.]+)", action):
            return f"{supplier(m[2])} changed the price of {part(m[1])} from ₹{m[3]} to ₹{m[4]}"
    if table == "PROJECT_PART":
        if m := re.match(r"(INSERT|UPDATE|DELETE) project=(\d+) comp=(\d+) qty[ =](\d+)(?:->(\d+))?", action):
            project = projects.get(int(m[2]), f"project {m[2]}")
            return {"INSERT": f"{project} needs {m[4]} × {part(m[3])}",
                    "UPDATE": f"{project} now needs {m[5]} × {part(m[3])}, was {m[4]}",
                    "DELETE": f"Took {part(m[3])} off the list for {project}"}[m[1]]
    if table == "APP_USER":
        if m := re.match(r"INSERT (\S+) role=(\w+)", action):
            return f"Added user {m[1]} as {m[2].lower()}"
        if m := re.match(r"LOCKED (\S+) until .* after (\d+)", action):
            return f"{m[1]} was locked out after {m[2]} wrong passwords"
        if m := re.match(r"UNLOCK (\S+)", action):
            return f"{m[1]} can sign in again"
    if m := re.match(r"UPDATE (.+?) (reorder|deadline) (\S+)->(\S+)(.*)$", action):
        same = m[3] == m[4]
        first = "" if same else f"{'reorder level' if m[2] == 'reorder' else 'deadline'} {m[3]} to {m[4]}"
        changes = [c for c in (first, m[5].strip().replace("->", " to ")) if c]
        return f"Edited {m[1]}" + (f": {', '.join(changes)}" if changes else "")
    if m := re.match(r"INSERT (.+?)(?: deadline=(\S+))?$", action):
        return f"Added {m[1]}" + (f", due {m[2]}" if m[2] else "")
    return action
