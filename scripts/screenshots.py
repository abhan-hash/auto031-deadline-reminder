"""Capture dashboard screenshots for the presentation (uses system Chrome via Playwright)."""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8031"
OUT = Path(__file__).resolve().parent.parent / "shots"
OUT.mkdir(exist_ok=True)


def shot(page, name, selector=None, full=False):
    page.wait_for_timeout(700)
    if selector:
        page.locator(selector).first.screenshot(path=str(OUT / f"{name}.png"))
    else:
        page.screenshot(path=str(OUT / f"{name}.png"), full_page=full)
    print("saved", name)


def pick(page, label):
    page.locator("#eventTabs button", has_text=label).click()
    page.click("#runBtn")
    page.wait_for_function("document.querySelector('#runMsg').textContent !== 'Running…'", timeout=120000)
    page.wait_for_timeout(800)
    msg = page.text_content("#runMsg")
    if msg:
        print("runMsg:", label, msg)


with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
    page.request.post(f"{BASE}/api/reset")
    page.goto(BASE, wait_until="networkidle", timeout=120000)
    shot(page, "01_hero")

    pick(page, "Normal event")
    page.locator("#trigger").scroll_into_view_if_needed()
    shot(page, "02_trigger_normal", "#trigger .split")
    shot(page, "03_review", "#review")
    shot(page, "04_decisions", "#decisions .table-wrap")

    page.fill("#reviewer", "Course Coordinator")
    # approve the first two drafts, reject the rest
    segs = page.locator(".draft .seg")
    for i in range(min(2, segs.count())):
        segs.nth(i).locator("button[data-a=approve]").click()
    page.click("#submitReview")
    page.wait_for_timeout(2500)
    shot(page, "05_after_approval", "#trigger .split")

    pick(page, "Invalid event")
    shot(page, "06_invalid", "#trigger .split")
    pick(page, "Simulated outage")
    shot(page, "07_outage", "#trigger .split")
    pick(page, "Transient failure")
    shot(page, "08_transient", "#trigger .split")
    pick(page, "Repeated event")
    shot(page, "09_repeat", "#trigger .split")

    page.reload(wait_until="networkidle")
    page.wait_for_timeout(3000)
    shot(page, "10_runs", "#decisions")
    shot(page, "11_deeper", "#deeper")
    page.locator("#graphBox svg").first.screenshot(path=str(OUT / "12_graph.png"))
    shot(page, "13_full", full=True)
    b.close()
    page = None

# leave the public demo clean
import httpx  # noqa: E402

httpx.post(f"{BASE}/api/reset", timeout=60)
print(json.dumps(sorted(x.name for x in OUT.iterdir())))
