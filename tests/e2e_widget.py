r"""Browser test of the GovBot widget inside the real mock app, in DEMO mode (no gateway): Playwright + system Edge.

Needs: the mock app's venv with dropin-govbot installed (pip install -e C:\test\1jack\govbot) and a scratch server WITHOUT the
GOVBOT_* variables, so the widget answers locally:
  cd C:\test\1jack\app
  set GOVBOT_GATEWAY_URL= & set GOVBOT_SECRET_KEY= & set APP_DB_URL=sqlite:///data/e2e.db & .venv\Scripts\python -m uvicorn backend.main:app --port 8001
Run:
  C:\test\1jack\app\.venv\Scripts\python C:\test\1jack\govbot\tests\e2e_widget.py [shots_dir]
Note: Playwright selectors pierce shadow DOM, so app elements are scoped with #screen and widget ones with govbot-widget.
What it proves: the widget is only a chat window. It shows text and tables (escaped), tells the host app after each answer
(govbot:changed), and never touches the host's form.
"""
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("GOVBOT_E2E_BASE", "http://127.0.0.1:8001")
shots = Path(sys.argv[1] if len(sys.argv) > 1 else "shots")
shots.mkdir(exist_ok=True, parents=True)
MSG = "toi ten la Luong ngoc huy, toi sinh nam 2005 <b>dam</b> <img src=x onerror=window.__pwned=1>"

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=True)
    p = b.new_page(viewport={"width": 700, "height": 900})
    errs, reqs = [], []
    p.on("pageerror", lambda e: errs.append(str(e)))
    p.on("console", lambda m: m.type == "error" and errs.append(m.text))
    p.on("request", lambda r: reqs.append(r))

    def msgs():
        return p.evaluate("document.querySelector('govbot-widget').shadowRoot.querySelector('.msgs').innerText")

    def bot_say(text, timeout=8000):
        p.wait_for_function("t => document.querySelector('govbot-widget').shadowRoot.querySelector('.msgs').innerText.includes(t)", arg=text, timeout=timeout)

    def send(text):
        p.fill("govbot-widget input[name=q]", text)
        p.press("govbot-widget input[name=q]", "Enter")

    # 1) logged out: the assistant is hidden
    p.goto(BASE)
    p.wait_for_selector(".login")
    assert p.evaluate("getComputedStyle(document.querySelector('govbot-widget')).display") == "none", "widget must be hidden on the login screen"

    # 2) log in, open a profile update form: the launcher appears and the greeting is generic (it knows nothing about the app)
    p.fill("#lg_u", "moi"); p.click("[data-act=login]")
    p.wait_for_selector(".cta"); p.click(".cta")
    p.wait_for_selector("#screen .fab"); p.click("#screen .fab")
    p.wait_for_selector("#fbody")
    p.wait_for_selector("govbot-widget .fab", state="visible")
    p.click("govbot-widget .fab")
    bot_say("Chào đồng chí, tôi là GovBot")
    assert "hồ sơ" not in msgs().lower(), "the greeting must not assume a form-filling app"
    p.screenshot(path=shots / "w01_greeting.png")

    # 3) a message: the answer is text + a table, nothing is escaped into markup, the form is untouched, and the host is told
    before = p.input_value("#df_full_name")
    p.evaluate("window.__changed = 0; document.querySelector('govbot-widget').addEventListener('govbot:changed', () => window.__changed++)")
    lists_before = len([r for r in reqs if r.url.endswith("/api/updates") and r.method == "GET"])
    send(MSG)
    bot_say("Nội dung đã nhận")
    cells = p.locator("govbot-widget .gb-table tbody td").all_inner_texts()
    assert cells[0] == "text" and "<b>dam</b>" in cells[1] and "Luong ngoc huy" in cells[1], cells        # shown literally, as text
    assert p.evaluate("window.__pwned") is None, "markup from the answer must never run"
    assert p.locator("govbot-widget .msgs b, govbot-widget .msgs img").count() == 0
    assert p.input_value("#df_full_name") == before, "the widget must never change the host's form"
    assert p.evaluate("window.__changed") == 1, "the host must be told once per valid answer"
    p.wait_for_timeout(800)                                                                                 # let the host's reload settle
    assert len([r for r in reqs if r.url.endswith("/api/updates") and r.method == "GET"]) > lists_before, "the host reloads its own data after an answer"
    p.screenshot(path=shots / "w02_table.png")

    # 4) nothing submitted or deleted anything on the host
    assert not [r for r in reqs if r.url.endswith("/submit") or r.method == "DELETE"], "nothing may submit or delete"

    # 5) closing the panel brings the launcher back
    p.click("govbot-widget [data-gb=close]")
    p.wait_for_selector("govbot-widget .fab", state="visible")

    # host-app behaviour, not GovBot: /auth/me answers 401 on the login screen; POST /updates answers 409 when a draft already exists (re-run)
    errs = [e for e in errs if "status of 401" not in e and "status of 409" not in e]
    assert not errs, errs
    print("OK: demo widget passed: text and table shown, escaped, host informed, host form untouched, no JS errors")
    b.close()
