"""Capture report screenshots of every page (run on a freshly seeded database, app on :5050)."""
import os
from datetime import date, timedelta

from playwright.sync_api import sync_playwright

BASE = os.getenv("BASE_URL", "http://127.0.0.1:5050")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screenshots", "report")
os.makedirs(OUT, exist_ok=True)


def login(page, u, p):
    page.goto(f"{BASE}/logout")
    page.fill("input[name=username]", u)
    page.fill("input[name=password]", p)
    page.click("button:has-text('Log in')")


def shot(page, name):
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(300)
    page.screenshot(path=f"{OUT}/{name}.png")


with sync_playwright() as pw:
    b = pw.chromium.launch()
    page = b.new_context(viewport={"width": 1280, "height": 860}, device_scale_factor=1.5).new_page()
    today = date.today()

    page.goto(f"{BASE}/logout"); shot(page, "B01_login")

    # read-only pages first, on the untouched seed data
    login(page, "admin", "admin123")
    page.goto(f"{BASE}/?component_id=12"); page.wait_for_timeout(800); shot(page, "B02_dashboard")
    page.goto(f"{BASE}/suppliers"); shot(page, "B06_reliability")
    page.goto(f"{BASE}/forecast?component_id=5"); page.wait_for_timeout(800); shot(page, "B07_forecast")
    page.goto(f"{BASE}/components/12"); shot(page, "B08_component_detail")
    page.goto(f"{BASE}/inventory"); shot(page, "B13_inventory")
    page.goto(f"{BASE}/reorder"); shot(page, "B14_reorder")
    page.goto(f"{BASE}/search?q=decoupling"); shot(page, "B09_search")
    page.goto(f"{BASE}/components/new")
    page.fill("input[name=part_number]", "res 10k")
    page.fill("input[name=name]", "R")
    page.fill("input[name=reorder_level]", "-5")
    page.click("button:has-text('Add part')"); shot(page, "B12_validation")

    # a project with a parts list
    page.goto(f"{BASE}/projects")
    page.click("button:has-text('New project')")
    page.fill("input[name=name]", "Autonomous Rover")
    page.fill("input[name=team]", "Robotics Club")
    page.fill("input[name=deadline_date]", (today + timedelta(days=45)).isoformat())
    page.click("button:has-text('Add project')")
    page.wait_for_url("**/projects/*")
    for part, n in (("IC-ESP32-WROOM", 30), ("IC-L293D", 20), ("CAP-100N-0805", 150), ("LED-RED-5MM", 400)):
        page.click("button:has-text('Add part')")
        page.select_option(".modal.show select[name=component_id]", label=part)
        page.fill(".modal.show input[name=quantity]", str(n))
        with page.expect_navigation():
            page.click("button:has-text('Add to list')")
    shot(page, "B15_project")

    login(page, "member", "member123")
    page.goto(f"{BASE}/movements")
    page.select_option("select[name=component_id]", "1")
    page.click("label[for=type-OUT]")
    page.fill("input[name=qty]", "25")
    page.click("button:has-text('Record')"); shot(page, "B03_movement_ok")
    page.goto(f"{BASE}/movements?component_id=1&qty=20&component_id=12")
    page.locator("input[name=qty]").nth(1).fill("500")
    page.click("button:has-text('Record')"); shot(page, "B04_movement_rejected")

    page.goto(f"{BASE}/pos")
    page.click("button:has-text('New order')")
    page.select_option("select[name=supplier_id]", label="ShenZhen QuickParts")
    page.fill("input[name=order_date]", today.isoformat())
    page.fill("input[name=promised_date]", (today + timedelta(days=7)).isoformat())
    page.click("button:has-text('Create')")
    page.select_option("select[name=component_id]", "12"); page.fill("input[name=quantity]", "40")
    page.click("button:has-text('Add to order')")
    page.click("button:has-text('Mark delivered')"); shot(page, "B05_po_delivered")

    for _ in range(5):
        login(page, "riya", "wrong-password")
    login(page, "admin", "admin123")
    page.goto(f"{BASE}/admin/users"); shot(page, "B11_users_lockout")
    page.goto(f"{BASE}/audit"); shot(page, "B10_audit")
    b.close()
print("saved to", OUT)
