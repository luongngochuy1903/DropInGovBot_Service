r"""Browser test of the GovBot widget inside the real mock app (Playwright + system Edge).

Needs: the mock app's venv with dropin-govbot installed (pip install -e C:\test\1jack\govbot) and a scratch server:
  cd C:\test\1jack\app
  set APP_DB_URL=sqlite:///data/e2e.db & .venv\Scripts\python -m uvicorn backend.main:app --port 8001
Run:
  C:\test\1jack\app\.venv\Scripts\python C:\test\1jack\govbot\tests\e2e_widget.py [shots_dir]
Note: Playwright selectors pierce shadow DOM, so app elements are scoped with #screen and widget ones with govbot-widget.
"""
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("GOVBOT_E2E_BASE", "http://127.0.0.1:8001")
shots = Path(sys.argv[1] if len(sys.argv) > 1 else "shots")
shots.mkdir(exist_ok=True, parents=True)
MSG = "Tôi tên là nguyễn văn a, sinh ngày 12/03/1985, số CCCD 012345678901, giới tính Nam, số điện thoại 0912345678"

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=True)
    p = b.new_page(viewport={"width": 700, "height": 900})
    errs = []
    p.on("pageerror", lambda e: errs.append(str(e)))
    p.on("console", lambda m: m.type == "error" and errs.append(m.text))

    def bot_say(text, timeout=8000):
        p.wait_for_function("t => document.querySelector('govbot-widget').shadowRoot.querySelector('.msgs').innerText.includes(t)", arg=text, timeout=timeout)

    def send(text):
        p.fill("govbot-widget input[name=q]", text)
        p.press("govbot-widget input[name=q]", "Enter")

    def val(sel):
        return p.input_value(sel)

    # 1) logged out: the assistant is hidden
    p.goto(BASE)
    p.wait_for_selector(".login")
    assert p.evaluate("getComputedStyle(document.querySelector('govbot-widget')).display") == "none", "widget must be hidden on the login screen"

    # 2) log in, open a new profile update form: the launcher appears
    p.fill("#lg_u", "moi"); p.click("[data-act=login]")
    p.wait_for_selector(".cta"); p.click(".cta")
    p.wait_for_selector("#screen .fab"); p.click("#screen .fab")
    p.wait_for_selector("#fbody")
    p.wait_for_selector("govbot-widget .fab", state="visible")
    p.click("govbot-widget .fab")
    bot_say("Chào đồng chí, tôi là GovBot")
    p.screenshot(path=shots / "w01_greeting.png")

    # 3) text -> proposal; the form must NOT change before the user confirms
    before = val("#df_full_name")
    send(MSG)
    bot_say("Thông tin tôi đọc được")
    p.wait_for_selector("govbot-widget [data-gb=confirm]")
    assert val("#df_full_name") == before, "form changed before confirmation"
    rows = p.locator("govbot-widget .gb-row b").all_inner_texts()
    assert "Nguyễn Văn A" in rows and "1985-03-12" in rows and "012345678901" in rows, rows
    p.screenshot(path=shots / "w02_proposal.png")

    # 4) confirm -> the real form is filled, and the bot follows up with progress
    p.click("govbot-widget [data-gb=confirm]")
    bot_say("Đã điền xong")
    assert val("#df_full_name") == "Nguyễn Văn A"
    assert val("#df_dob") == "1985-03-12"
    assert val("#df_cccd") == "012345678901"
    assert val("#df_phone") == "0912345678"
    assert val("#df_gender") == "Nam"
    assert p.locator("govbot-widget .gb-bar").count() >= 1
    assert "✓ Đã thực hiện" in p.locator("govbot-widget .gb-done").first.inner_text()
    p.screenshot(path=shots / "w03_filled.png")

    # 5) cancel path: nothing changes
    send("tên là Trần Văn B")
    p.wait_for_selector("govbot-widget .gb-confirm:not(:has(.gb-done)) [data-gb=cancel]")
    p.click("govbot-widget .gb-confirm:not(:has(.gb-done)) [data-gb=cancel]")
    bot_say("Đã hủy, tôi chưa thay đổi")
    assert val("#df_full_name") == "Nguyễn Văn A", "cancel must not change the form"

    # 6) a quick-reply chip, and a refusal to submit while required fields are missing
    p.click("govbot-widget .gb-chip:has-text('Nộp hồ sơ') >> nth=0")
    bot_say("Chưa nộp được vì hồ sơ còn thiếu")
    p.screenshot(path=shots / "w04_submit_refused.png")

    # 7) guided question: the bot moves the user to the step and asks for the first missing field
    send("điền hồ sơ")
    bot_say("Ta bắt đầu từ trường đầu tiên")
    p.screenshot(path=shots / "w05_question.png")

    # 8) closing the panel brings the launcher back; leaving the form keeps the assistant available
    p.click("govbot-widget [data-gb=close]")
    p.wait_for_selector("govbot-widget .fab", state="visible")

    # host-app behaviour, not GovBot: /auth/me answers 401 on the login screen; POST /updates answers 409 when a draft already exists (re-run)
    errs = [e for e in errs if "status of 401" not in e and "status of 409" not in e]
    assert not errs, errs
    print("OK: widget flow passed, no JS errors")
    b.close()
