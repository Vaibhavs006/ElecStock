"""End-to-end browser tests (Playwright, headless Chromium) against the running app.

Run on a freshly seeded database with the app running on port 5050:
    pip install playwright && python -m playwright install chromium
    python test_ui.py            # screenshots go to screenshots/
"""
import base64
import os
import sys
from datetime import date, timedelta

from playwright.sync_api import Error, sync_playwright

BASE = os.getenv("BASE_URL", "http://127.0.0.1:5050")
SHOTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screenshots")
os.makedirs(SHOTS, exist_ok=True)
results = []


def check(tid, kind, desc, cond, note=""):
    results.append((tid, kind, desc, bool(cond), note))


def login(page, user, pw):
    for _ in range(3):  # a save still in progress can finish after the logout and restore the session
        page.goto(f"{BASE}/logout")
        if page.locator("input[name=username]").count():
            break
    page.fill("input[name=username]", user)
    page.fill("input[name=password]", pw)
    with page.expect_navigation():
        page.click("button:has-text('Log in')")


def shot(page, path):
    page.wait_for_load_state("networkidle")
    try:
        page.screenshot(path=path)
    except Error:  # Chromium can refuse while it is still painting the new page
        page.wait_for_timeout(500)
        page.screenshot(path=path)


def flash(page):
    return " ".join(page.locator(".alert").all_inner_texts())


def main():
    today = date.today()
    next_month = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 820})
        page = ctx.new_page()
        page.set_default_timeout(8000)

        # ---------------- security: authentication
        page.goto(f"{BASE}/")
        check("UI-01", "Security", "Unauthenticated request redirects to /login", "/login" in page.url)

        login(page, "member", "wrong-password")
        m1 = flash(page)
        login(page, "nobody_here", "whatever")
        m2 = flash(page)
        check("UI-02", "Security", "Wrong password and unknown user get the same generic message",
              m1 == m2 and "Invalid username or password" in m1, f"{m1!r} / {m2!r}")

        login(page, "admin' OR '1'='1", "x' OR '1'='1")
        check("UI-03", "Security", "SQL-injection payload in login is refused as an ordinary wrong login",
              "/login" in page.url and "Invalid username or password" in flash(page))

        for _ in range(5):
            login(page, "riya", "not-riyas-password")
        login(page, "riya", "riya123")
        shot(page, f"{SHOTS}/A_lockout.png")
        check("UI-04", "Security", "5 wrong passwords lock the account; the correct password is refused while locked",
              "locked for 15 minutes" in flash(page) and "/login" in page.url)

        r = ctx.request.post(f"{BASE}/login", form={"username": "admin", "password": "admin123"})
        check("UI-05", "Security", "POST without a CSRF token is rejected with HTTP 400", r.status == 400, str(r.status))

        login(page, "admin", "admin123")
        cookie = next(c for c in ctx.cookies() if c["name"] == "session")
        check("UI-06", "Security", "Session cookie is HttpOnly and SameSite=Lax",
              cookie["httpOnly"] and cookie["sameSite"] == "Lax", str(cookie))

        h = ctx.request.get(f"{BASE}/").headers
        check("UI-07", "Security", "CSP, X-Frame-Options DENY, nosniff and no-store headers are sent",
              "frame-ancestors 'none'" in h.get("content-security-policy", "") and h.get("x-frame-options") == "DENY"
              and h.get("x-content-type-options") == "nosniff" and h.get("cache-control") == "no-store")

        page.goto(f"{BASE}/search?q=%3Cscript%3Ealert(1)%3C%2Fscript%3E")
        html = page.content()
        check("UI-08", "Security", "Script in the search box is escaped by Jinja2, not executed",
              "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html)

        page.goto(f"{BASE}/logout")
        page.goto(f"{BASE}/login?next=//evil.example.com")
        page.fill("input[name=username]", "admin")
        page.fill("input[name=password]", "admin123")
        page.click("button:has-text('Log in')")
        check("UI-09", "Security", "Open redirect via ?next=//evil.example.com is ignored",
              page.url.rstrip("/") == BASE, page.url)

        login(page, "member", "member123")
        codes = [page.goto(f"{BASE}{u}").status for u in ("/components/new", "/audit", "/admin/users")]
        check("UI-10", "Security", "MEMBER gets HTTP 403 on admin pages (add component, audit log, users)",
              codes == [403, 403, 403], str(codes))

        # ---------------- validation: component & supplier (admin)
        login(page, "admin", "admin123")
        page.goto(f"{BASE}/components/new")
        page.fill("input[name=part_number]", "r1")
        page.fill("input[name=name]", "x")
        page.fill("input[name=reorder_level]", "-5")
        page.click("button:has-text('Add part')")
        n_err = page.locator(".invalid-feedback").count()
        shot(page, f"{SHOTS}/C_component_validation.png")
        check("UI-11", "Validation", "Component form shows all 4 field errors in one pass and keeps the values",
              n_err == 4 and page.input_value("input[name=name]") == "x", f"{n_err} errors")

        page.fill("input[name=part_number]", "RES-10K-0805")
        page.fill("input[name=name]", "Duplicate resistor")
        page.select_option("select[name=category]", "Resistor")
        page.fill("input[name=reorder_level]", "10")
        page.click("button:has-text('Add part')")
        shot(page, f"{SHOTS}/D_duplicate_part.png")
        check("UI-12", "Validation", "Duplicate part number is caught by the UNIQUE constraint and shown as a plain message",
              "already exists" in page.locator(".invalid-feedback").inner_text())

        page.fill("input[name=part_number]", "DIODE-1N4007")
        page.fill("input[name=name]", "1N4007 Rectifier Diode")
        page.select_option("select[name=category]", "Other")
        page.fill("input[name=reorder_level]", "50")
        page.click("button:has-text('Add part')")
        check("UI-13", "Validation", "Valid component is saved and its page opens",
              "DIODE-1N4007 added" in flash(page) and "DIODE-1N4007" in page.locator("h1").inner_text())

        page.goto(f"{BASE}/suppliers")
        page.click("button:has-text('New supplier')")
        page.fill("input[name=name]", "Mouser Electronics")
        page.fill("input[name=phone]", "12ab")
        page.fill("input[name=email]", "sales@mouser")
        page.click("button:has-text('Add supplier')")
        e = page.locator(".invalid-feedback").count()
        page.fill("input[name=phone]", "+91-80-4000-9999")
        page.fill("input[name=email]", "sales@mouser.example")
        page.click("button:has-text('Add supplier')")
        check("UI-14", "Validation", "Supplier phone/e-mail errors shown; corrected supplier is saved",
              e == 2 and "Mouser Electronics added" in flash(page), f"{e} errors")

        # ---------------- validation & integrity: stock movements
        login(page, "member", "member123")
        page.goto(f"{BASE}/movements")
        page.select_option("select[name=component_id]", "12")
        page.fill("input[name=qty]", "0")
        page.fill("input[name=moved_on]", (today + timedelta(days=3)).isoformat())
        page.click("button:text-is('Record')")
        e = page.locator(".invalid-feedback").all_inner_texts()
        check("UI-15", "Validation", "Movement with quantity 0 and a future date shows both errors",
              len(e) == 2 and any("future" in x for x in e), str(e))

        page.select_option("select[name=component_id]", "12")  # IC-ESP32-WROOM
        page.click("label[for=type-OUT]")
        page.fill("input[name=qty]", "500")
        page.fill("input[name=moved_on]", today.isoformat())
        page.click("button:text-is('Record')")
        shot(page, f"{SHOTS}/B_rejected.png")
        check("UI-16", "Integrity", "Over-issue (500 > on hand) is shown as REJECTED by the trigger",
              "REJECTED" in page.locator(".alert-danger").inner_text() and "Main Store has 12" in page.locator(".alert-danger").inner_text())

        page.goto(f"{BASE}/movements")
        page.select_option("select[name=component_id]", "1")  # RES-10K-0805
        page.fill("input[name=qty]", "10")
        page.click("button:text-is('Record')")
        check("UI-17", "Integrity", "Valid OUT is recorded with status OK and stock reduced",
              "Took out 10" in page.locator(".alert-success").inner_text())

        # ---------------- purchase orders
        page.goto(f"{BASE}/pos")
        page.click("button:has-text('New order')")
        page.fill("input[name=order_date]", today.isoformat())
        page.fill("input[name=promised_date]", (today - timedelta(days=2)).isoformat())
        page.click("button:has-text('Create')")
        shot(page, f"{SHOTS}/E_po_validation.png")
        check("UI-18", "Validation", "PO with promised date before order date is refused",
              "cannot be before the order date" in page.locator(".invalid-feedback").inner_text())

        page.fill("input[name=promised_date]", (today + timedelta(days=7)).isoformat())
        page.click("button:has-text('Create')")
        po_url = page.url
        page.click("button:has-text('Mark delivered')")
        no_items = "at least one item" in page.locator(".invalid-feedback").inner_text()
        page.select_option("select[name=component_id]", "12")
        page.fill("input[name=quantity]", "40")
        page.click("button:has-text('Add to order')")
        page.click("button:has-text('Mark delivered')")
        delivered = "now in stock" in flash(page)
        page.goto(f"{BASE}/components/12")
        check("UI-19", "Workflow", "PO cycle: delivery refused with no items; add item, deliver → IN movement booked",
              "/pos/" in po_url and no_items and delivered and page.locator("td:has-text('IN')").count() > 0)

        page.goto(f"{BASE}/search?q=motor")
        hits = page.locator(".head p").inner_text()
        check("UI-20", "Front end", "Datasheet search 'motor' returns ranked MongoDB results joined to stock",
              hits.startswith("4 result"), hits)

        page.goto(f"{BASE}/forecast")
        page.click("button:has-text('Save forecast')")
        check("UI-21", "Front end", "Forecast page runs the stored procedure for the month after the latest movement",
              "Forecast saved" in flash(page) and page.locator("td small", has_text=next_month.strftime("%b %y")).count() >= 18)

        page.goto(f"{BASE}/inventory")
        page.click("button:has-text('Running low')")
        low_rows = page.locator("tbody tr:visible").count()
        page.click("button:has-text('All')")
        page.fill("[data-search]", "resistor")
        check("UI-22", "Front end", "Inventory: the low filter shows only low parts, and typing filters by name",
              low_rows == page.locator("tr[data-tags*=low]").count() >= 2 and page.locator("tbody tr:visible").count() == 4)

        # ---------------- admin screens
        page.goto(f"{BASE}/projects")
        no_form = page.locator("button:has-text('Add project')").count() == 0
        code = page.goto(f"{BASE}/components/12/edit").status
        check("UI-23", "Security", "MEMBER can view projects but gets no add form, and HTTP 403 on component edit",
              no_form and code == 403, f"{no_form} {code}")

        login(page, "admin", "admin123")
        page.goto(f"{BASE}/components/12/edit")
        page.fill("input[name=reorder_level]", "-1")
        page.click("button:has-text('Save changes')")
        bad = page.locator(".invalid-feedback").count() == 1
        page.fill("input[name=reorder_level]", "25")
        page.click("button:has-text('Save changes')")
        check("UI-24", "Admin", "Component edit: invalid value refused, valid change saved",
              bad and "Changes saved" in flash(page) and page.locator("[data-stat=reorder]").inner_text() == "25")

        page.select_option("select[name=supplier_id]", label="Element14 India")
        page.fill("input[name=unit_price]", "0")
        page.click("button:has-text('Save')")
        bad = "Price must be" in page.locator(".invalid-feedback").inner_text()
        for price in ("199.50", "210.75"):  # second save must update, not add a second row
            page.select_option("select[name=supplier_id]", label="Element14 India")
            page.fill("input[name=unit_price]", price)
            page.click("button:has-text('Save')")
        row = page.locator("tr:has-text('Element14 India')")
        check("UI-25", "Admin", "Supplier price: zero refused, new price added, second save updates it",
              bad and row.count() == 1 and "210.75" in row.inner_text())

        page.goto(f"{BASE}/projects")
        page.click("button:has-text('New project')")
        page.click("button:has-text('Add project')")
        bad = page.locator(".invalid-feedback").count() == 2
        page.fill("input[name=name]", "Drone Challenge")
        page.fill("input[name=deadline_date]", "2027-03-15")
        page.click("button:has-text('Add project')")
        page.wait_for_url("**/projects/*")
        page.click("button:has-text('Edit')")
        page.fill(".modal.show input[name=deadline_date]", "2027-04-20")
        page.click("button:has-text('Save changes')")
        page.wait_for_selector(".alert-success:has-text('Changes saved')")
        check("UI-26", "Admin", "Project: empty form refused, project added, deadline edited",
              bad and "20 Apr 2027" in page.locator(".head").inner_text())

        page.goto(f"{BASE}/projects")
        page.click("button:has-text('New project')")
        page.fill("input[name=name]", "Robotics Final")
        page.fill("input[name=deadline_date]", (next_month + timedelta(days=9)).isoformat())
        with page.expect_navigation():
            page.click("button:has-text('Add project')")
        page.goto(f"{BASE}/forecast")
        check("UI-28", "Forecast", "A deadline next month raises every forecast by the learned factor",
              "deadline is close" in page.locator(".head").inner_text() and "learned from past deadline" in page.content())

        # ---------------- locations & transfers
        def transfer(src, dst, qty):
            page.goto(f"{BASE}/locations")
            page.select_option("select[name=component_id]", label="RES-10K-0805")
            page.select_option("select[name=from_id]", label=src)
            page.select_option("select[name=to_id]", label=dst)
            page.fill("input[name=qty]", str(qty))
            page.click("button:text-is('Transfer')")
            return flash(page) + " ".join(page.locator(".invalid-feedback").all_inner_texts())
        cells = lambda: [int(x.replace(",", "")) for x in page.locator("tr:has-text('RES-10K-0805') td.text-end").all_inner_texts()[:3]]
        page.goto(f"{BASE}/locations")
        main0, lab0, total0 = cells()
        same = transfer("Main Store", "Main Store", 5)
        moved = transfer("Main Store", "Electronics Lab", 200)
        after = cells()
        refused = transfer("Electronics Lab", "Main Store", 201)
        check("UI-29", "Locations", "Transfer: same place refused, 200 moved with the total unchanged, 201 back REJECTED",
              "different location" in same and "Moved 200" in moved and after == [main0 - 200, lab0 + 200, total0]
              and "only 200" in refused and cells() == after, f"{same} | {moved} | {after} | {refused}")
        page.click("button:has-text('New location')")
        page.fill("input[name=name]", "main store")
        page.click("button:has-text('Add location')")
        check("UI-30", "Locations", "Duplicate location name is refused with a plain message",
              "already exists" in page.locator(".invalid-feedback").inner_text())

        # ---------------- alerts & reorder
        page.goto(f"{BASE}/")
        box = page.locator("#alerts").inner_text()
        check("UI-31", "Alerts", "Dashboard lists late deliveries and low stock; the menu shows the count",
              "days late" in box and "LED-RED-5MM: 150 left" in box
              and page.locator("a:has-text('Alerts') .badge").inner_text() == str(page.locator("#alerts .py-1").count()), box)
        page.goto(f"{BASE}/reorder")
        n = page.locator("input[name=pick]").count()
        row = page.locator("tr:has-text('LED-RED-5MM')")
        nums = [int(x) for x in row.locator("td.text-end").all_inner_texts()]
        qty = int(row.locator("input[type=number]").input_value())
        formula = qty == nums[3] + nums[2] - nums[0] - nums[1]
        row.locator("input[type=number]").fill("0")
        page.click("button:has-text('Create purchase orders')")
        bad = page.locator(".invalid-feedback").count() == 1
        page.locator("tr:has-text('LED-RED-5MM') input[type=number]").fill(str(qty))
        page.click("button:has-text('Create purchase orders')")
        made = flash(page)
        order_no = page.url.rsplit("/", 1)[-1]
        page.goto(f"{BASE}/reorder")
        check("UI-32", "Reorder", "Suggested quantity follows the formula, zero refused, orders created, nothing is suggested twice",
              n >= 2 and formula and bad and "Created order #" in made and page.locator("input[name=pick]:not([disabled])").count() == 0,
              f"{n} {nums} {qty} {bad} {made}")

        if order_no.isdigit():  # one supplier, so the new order opened by itself
            page.goto(f"{BASE}/pos/{order_no}")
        else:
            page.goto(f"{BASE}/pos?show=open")
            page.locator("tbody a").first.click()
        page.click("button:has-text('Cancel order')")
        cancelled = "cancelled" in flash(page)
        page.goto(f"{BASE}/reorder")
        check("UI-35", "Orders", "Cancelling an open order puts its parts back on the list to order",
              cancelled and page.locator("input[name=pick]:not([disabled])").count() >= 1)

        # ---------------- several parts, undo, history
        stock_of = lambda cid: int(page.evaluate(f"fetch('/components/{cid}').then(r=>r.text()).then(t=>new DOMParser().parseFromString(t,'text/html').querySelector('.stats strong').textContent)").replace(",", ""))
        page.goto(f"{BASE}/movements?component_id=1&qty=20&component_id=2&qty=30")
        before = stock_of(1), stock_of(2), stock_of(9)
        page.click("button:has-text('Add another part')")
        last = page.locator("[data-line]").last
        last.locator("select").select_option("9")
        last.locator("input").fill("99999")
        page.click("button:text-is('Record')")
        none_taken = "nothing was taken" in page.locator(".alert-danger").inner_text() and (stock_of(1), stock_of(2), stock_of(9)) == before
        kept = page.locator("[data-line]").count() == 3
        page.locator("[data-line]").last.locator("[data-remove]").click()
        page.click("button:has-text('Try again')")
        both = page.locator(".alert-success").inner_text()
        check("UI-37", "Basket", "Three parts, one short: nothing taken and the list is kept; without it the other two go through",
              none_taken and kept and "20 ×" in both and "30 ×" in both and (stock_of(1), stock_of(2)) == (before[0] - 20, before[1] - 30), both)
        page.goto(f"{BASE}/movements?component_id=12&qty=5000")
        have = stock_of(12)
        page.click("button:text-is('Record')")
        page.click("button:has-text(\"Take what's available\")")
        page.wait_for_selector(".alert-success")
        check("UI-38", "Basket", "'Take what's available' takes exactly what is there", stock_of(12) == 0 and f"{have} ×" in page.locator(".alert-success").inner_text())
        with page.expect_navigation():
            page.locator("tr:has-text('IC-ESP32-WROOM') button:has-text('Undo')").first.click()
        undone = "Undone" in flash(page) and stock_of(12) == have
        page.goto(f"{BASE}/history?component_id=12")
        rows = page.locator("tbody tr").all_inner_texts()
        check("UI-39", "Undo", "Undo puts the parts back; both entries stay in the history and can't be undone again",
              undone and "Undo" in rows[0] and "Undone" in rows[1] and page.locator("tbody tr").nth(1).locator("button").count() == 0, str(rows[:2]))
        page.goto(f"{BASE}/history?kind=OUT")
        first = page.locator("tbody tr").count()
        page.click("a[rel=next]")
        on_two = "Page 2 of" in page.locator(".pager").inner_text() and "kind=OUT" in page.url
        page.select_option("select[name=kind]", "rejected")
        page.wait_for_url("**kind=rejected**")
        tags = page.locator("tbody .tag").all_inner_texts()
        check("UI-40", "History", "25 entries a page, filters survive paging, and Rejected shows only rejected entries",
              first == 25 and on_two and tags and set(tags) == {"Rejected"}, f"{first} {page.url} {set(tags)}")

        # ---------------- project parts lists
        page.goto(f"{BASE}/projects")
        page.click("text=Drone Challenge")
        for cid, need in (("5", "10"), ("13", "500")):
            page.click("button:has-text('Add part')")
            page.locator(".modal.show select[name=component_id]").select_option(cid)
            page.fill(".modal.show input[name=quantity]", need)
            with page.expect_navigation():
                page.click("button:has-text('Add to list')")
        listed = page.locator("table").first.inner_text()
        missing = 500 - stock_of(13)
        ok = "Ready to take" in listed and f"{missing} missing" in listed
        project_url = page.url
        with page.expect_navigation():
            page.click("button:has-text(\"Order what's missing\")")
        ordered = "Created order" in flash(page) and str(missing) in page.locator("tr:has-text('IC-L293D')").inner_text()
        page.goto(project_url)
        way = "On the way" in page.locator("tr:has-text('IC-L293D')").inner_text() and page.locator("button:has-text(\"Order what's missing\")").count() == 0
        check("UI-41", "Projects", "Parts list shows what is missing, orders exactly that much, then offers no second order", ok and ordered and way, f"{listed} {missing}")
        page.click("text=Take out what's ready")
        filled = [(x.locator("select").input_value(), x.locator("input").input_value()) for x in page.locator("[data-line]").all()]
        page.click("button:text-is('Record')")
        page.wait_for_selector(".alert-success")
        page.goto(project_url)
        check("UI-42", "Projects", "'Take out what's ready' fills in the form for the project, and the list updates afterwards",
              ("5", "10") in filled and "Done" in page.locator("tr:has-text('CAP-100N-0805')").first.inner_text()
              and page.locator(".tile strong").nth(1).inner_text() != "₹0.00", str(filled))

        # ---------------- photos
        page.goto(f"{BASE}/components/3")
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
        with page.expect_navigation():
            page.set_input_files("input[name=photo]", {"name": "x.png", "mimeType": "image/png", "buffer": b"<script>alert(1)</script>"})
        fake = "isn't a photo" in flash(page)
        with page.expect_navigation():
            page.set_input_files("input[name=photo]", {"name": "x.png", "mimeType": "image/png", "buffer": png})
        src = page.locator(".photo-big").get_attribute("src")
        img = ctx.request.get(f"{BASE}{src}")
        with page.expect_navigation():
            page.click("button:has-text('Remove')")
        check("UI-43", "Photos", "A disguised script is refused; a real picture is stored as a JPEG and can be removed",
              fake and img.headers["content-type"] == "image/jpeg" and img.body()[:2] == b"\xff\xd8" and page.locator(".photo-big").count() == 0)

        # ---------------- scanner: a photo of a label, as on a phone without https
        page.goto(f"{BASE}/labels")
        label = page.locator(".qr-label:has-text('IC-ESP32-WROOM') img").screenshot()
        page.goto(f"{BASE}/movements")
        page.click("button:has-text('Scan a label')")
        page.wait_for_selector("[data-scan-text]:not(:has-text('Starting'))")
        page.set_input_files("[data-scan-file]", {"name": "l.png", "mimeType": "image/png", "buffer": label})
        page.wait_for_selector("[data-scan-text]:has-text('Added')")
        page.click("#scan button:has-text('Done')")
        check("UI-44", "Scanner", "A photo of a label adds that part to the list",
              page.locator("[data-line] select").first.input_value() == "12")

        # ---------------- the cabinet
        page.goto(f"{BASE}/movements")
        page.fill("[data-search]", "resistor")
        shown = page.locator(".drawer:visible").count()
        page.click(".drawer:has-text('RES-1K-0603')")
        page.keyboard.type("7")
        page.fill("[data-search]", "")
        page.click(".drawer:has-text('CAP-100N-0805')")
        page.click(".drawer:has-text('RES-1K-0603')")  # again: must not add a second line
        lines = [(x.locator("select").input_value(), x.locator("input").input_value()) for x in page.locator("[data-line]").all()]
        page.goto(f"{BASE}/inventory")
        page.click("[data-view=cabinet]")
        page.reload()
        check("UI-45", "Cabinet", "Tapping drawers fills the list without duplicates; the cabinet view is remembered",
              shown == 4 and lines == [("3", "7"), ("5", "")] and page.locator(".drawer:visible").count() > 10
              and page.locator("tbody tr:visible").count() == 0, f"{shown} {lines}")
        page.click("[data-view=list]")

        # ---------------- show the SQL
        page.goto(f"{BASE}/admin/users")
        off = page.locator("#sql").count() == 0
        with page.expect_navigation():
            page.locator(".sqlbtn:visible").click()
        page.click("button:has-text('New user')")
        page.fill("input[name=username]", "sqltest")
        page.fill("input[name=password]", "Secret12345")
        page.fill("input[name=confirm]", "Secret12345")
        with page.expect_navigation():
            page.click("button:has-text('Add user')")
        shown = page.locator("#sql").inner_text()
        check("UI-46", "Show SQL", "Shows what saving did and the trigger it fired, but never a password or its hash",
              off and "INSERT INTO APP_USER" in shown and "fired trg_user_after_insert" in shown and "COMMIT" in shown
              and "hidden password hash" in shown and "scrypt:" not in page.content() and "Secret12345" not in page.content(), shown[:300])
        page.goto(f"{BASE}/movements?component_id=12&qty=90000")
        page.click("button:text-is('Record')")
        page.wait_for_selector(".alert-danger")
        tx = page.locator(".tx")
        inside = tx.inner_text()
        ideas = page.locator(".ideas b").all_inner_texts()
        page.click(".sqljump")
        for _ in range(30):  # the scroll is animated
            top = page.evaluate("document.querySelector('#sql').getBoundingClientRect().top")
            if top < 200:
                break
            page.wait_for_timeout(100)
        check("UI-48", "Show SQL", "A rejected take-out appears as one transaction with its trigger explained; the button jumps to the panel",
              tx.count() == 1 and "SAVEPOINT" in inside and "fired trg_stock_before_insert" in inside and inside.rstrip().endswith("COMMIT")
              and {"Transaction", "Trigger", "Savepoint", "Parameterized"} <= set(ideas) and "marks the entry REJECTED" in page.locator("#sql").inner_text() and top < 200, f"{ideas} {top}")
        page.goto(f"{BASE}/search?q=motor")
        both = page.locator("#sql").inner_text()
        page.goto(f"{BASE}/inventory")
        view = "v_current_stock" in page.locator("#sql").inner_text() and "CREATE VIEW v_current_stock" in page.locator("#sql").text_content()
        with page.expect_navigation():
            page.locator(".sqlbtn:visible").click()
        check("UI-47", "Show SQL", "Lists MongoDB and MySQL queries and the views behind them; the switch turns it off again",
              "db.component_specs.find" in both and "LIKE %s" in both and view and page.locator("#sql").count() == 0)

        # the quantity warning appears before anything is sent
        page.goto(f"{BASE}/movements?component_id=1")
        page.fill("input[name=qty]", "99999")
        warn = page.locator("[data-avail]").inner_text()
        page.click("label[for=type-IN]")
        check("UI-36", "Front end", "Take-out form warns when there is not enough, and stops warning for Put in",
              "would be rejected" in warn and "after this" in page.locator("[data-avail]").inner_text(), warn)

        # ---------------- exports & QR
        get = lambda u: ctx.request.get(f"{BASE}{u}")
        csv = get(f"/export/movements.csv?from={today}&to={today}").text()
        pdf = get("/export/stock.pdf")
        check("UI-33", "Export", "CSV holds only the chosen dates; PDF is a real PDF; bad date gives HTTP 400",
              csv.count("\n") > 3 and all(str(today) in x for x in csv.strip().splitlines()[1:])
              and pdf.body().startswith(b"%PDF") and get("/export/stock.xls").status == 404
              and get("/export/movements.csv?from=soon").status == 400, csv[:200])
        svg = get("/components/12/qr.svg")
        page.goto(f"{BASE}/logout")
        page.goto(f"{BASE}/movements?component_id=12")  # what the QR code opens on a phone
        page.fill("input[name=username]", "member")
        page.fill("input[name=password]", "member123")
        page.click("button:has-text('Log in')")
        check("UI-34", "QR", "Scanning a label survives the login page and opens the form with the part chosen",
              "<svg" in svg.text() and page.input_value("select[name=component_id]") == "12", page.url)
        login(page, "admin", "admin123")

        def add_user(name, pw, confirm):
            page.goto(f"{BASE}/admin/users")
            page.click("button:has-text('New user')")
            page.fill("input[name=username]", name)
            page.fill("input[name=password]", pw)
            page.fill("input[name=confirm]", confirm)
            with page.expect_navigation():
                page.click("button:has-text('Add user')")
            return " ".join(page.locator(".invalid-feedback").all_inner_texts())
        weak = add_user("kiran", "short", "short")
        mismatch = add_user("kiran", "kiran12345", "kiran99999")
        taken = add_user("member", "kiran12345", "kiran12345")
        add_user("kiran", "kiran12345", "kiran12345")
        login(page, "kiran", "kiran12345")
        check("UI-27", "Admin", "User: weak, mismatched and taken refused; new user created and can sign in",
              "8–128" in weak and "do not match" in mismatch and "already taken" in taken
              and page.locator(".navbar-text").inner_text().startswith("kiran"), f"{weak} | {mismatch} | {taken}")

        # ---------------- system: unlock + audit
        login(page, "admin", "admin123")
        page.goto(f"{BASE}/admin/users")
        shot(page, f"{SHOTS}/G_users_locked.png")
        with page.expect_navigation():
            page.locator("tr:has-text('riya') button:has-text('Unlock')").click()
        login(page, "riya", "riya123")
        check("ST-01", "System", "Admin unlocks the locked account; the user can then sign in",
              page.url.rstrip("/") == BASE, page.url)

        login(page, "admin", "admin123")
        page.goto(f"{BASE}/audit")
        txt = page.locator("table").inner_text()
        shot(page, f"{SHOTS}/F_audit.png")
        check("ST-02", "System", "Audit log shows the lock, the unlock (by admin) and the rejected issue (by member)",
              "riya was locked out" in txt and "riya can sign in again" in txt and "Rejected: tried to take out 500" in txt
              and "Added user kiran as member" in txt and "from ₹199.50 to ₹210.75" in txt)

        browser.close()

    for tid, kind, desc, ok, note in results:
        print(f"{tid:6} {'PASS' if ok else 'FAIL'}  [{kind}] {desc}" + ("" if ok else f"  -> {note}"))
    passed = sum(r[3] for r in results)
    print(f"\n{passed} / {len(results)} passed")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
