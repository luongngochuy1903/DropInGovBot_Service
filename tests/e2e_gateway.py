r"""Browser test: the widget inside the real mock app, talking to a REAL running GovBot gateway (Playwright + system Edge).

Setup (see README): a gateway on :8100 with a tenant whose origin is the mock app's origin, and the mock app started with
GOVBOT_GATEWAY_URL / GOVBOT_SECRET_KEY. Then:
  C:\test\1jack\app\.venv\Scripts\python C:\test\1jack\govbot\tests\e2e_gateway.py <secret_key> [shots_dir]
Env: GOVBOT_E2E_BASE (the mock app, default http://127.0.0.1:8011).
It also proves the host's secret key never reaches the browser.
"""
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("GOVBOT_E2E_BASE", "http://127.0.0.1:8011")
SECRET = sys.argv[1]
shots = Path(sys.argv[2] if len(sys.argv) > 2 else "shots")
shots.mkdir(exist_ok=True, parents=True)

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=True)
    p = b.new_page(viewport={"width": 700, "height": 900})
    errs, reqs, bodies = [], [], []
    p.on("pageerror", lambda e: errs.append(str(e)))
    p.on("console", lambda m: m.type == "error" and errs.append(m.text))
    p.on("request", lambda r: reqs.append(r))

    def on_response(r):
        try:
            bodies.append((r.url, r.text()))
        except Exception:
            pass
    p.on("response", on_response)

    def bot_say(text, timeout=8000):
        p.wait_for_function("t => document.querySelector('govbot-widget').shadowRoot.querySelector('.msgs').innerText.includes(t)", arg=text, timeout=timeout)

    def send(text):
        p.fill("govbot-widget input[name=q]", text)
        p.press("govbot-widget input[name=q]", "Enter")

    # 1) logged out: no token is requested and the widget is hidden
    p.goto(BASE)
    p.wait_for_selector(".login")
    assert not [r for r in reqs if "/api/govbot/token" in r.url], "a token must not be requested before login"
    assert p.evaluate("getComputedStyle(document.querySelector('govbot-widget')).display") == "none"

    # 2) log in and open a form; the assistant opens
    p.fill("#lg_u", "moi"); p.click("[data-act=login]")
    p.wait_for_selector(".cta"); p.click(".cta")
    p.wait_for_selector("#screen .fab"); p.click("#screen .fab")
    p.wait_for_selector("#fbody")
    p.click("govbot-widget .fab")
    bot_say("Chào đồng chí, tôi là GovBot")

    # 3) a real turn through the gateway (the stub LLM answers; the envelope is validated twice: gateway and widget)
    send("Tôi tên là Nguyễn Văn A")
    bot_say("Gateway thử nghiệm")
    assert "còn thiếu" in p.locator("govbot-widget .msgs").inner_text()
    p.screenshot(path=shots / "g01_gateway_reply.png")

    # 4) a quick-reply chip goes through the gateway too
    p.click("govbot-widget .gb-chip:has-text('Xem tiến độ') >> nth=0")
    p.wait_for_function("() => document.querySelector('govbot-widget').shadowRoot.querySelectorAll('.m.b').length >= 3")

    # 5) what went over the wire
    gw = [r for r in reqs if ":8100" in r.url]
    paths = [r.url.split(":8100")[1] for r in gw if r.method == "POST"]
    assert paths[0] == "/v1/session" and paths.count("/v1/session") == 1 and paths.count("/v1/chat") >= 2, paths
    for r in gw:
        if r.method == "POST":
            assert r.headers["authorization"].startswith("Bearer gbt1."), "the widget must use the short-lived token"
    assert len([r for r in reqs if "/api/govbot/token" in r.url]) == 1, "one token request: it is reused"

    # 6) the host's secret key must never reach the browser
    for r in reqs:
        assert SECRET not in r.url and SECRET not in str(r.headers) and SECRET not in (r.post_data or ""), r.url
    for url, body in bodies:
        assert SECRET not in body, url
    assert SECRET not in p.content() and SECRET not in p.evaluate("JSON.stringify(Object.assign({}, localStorage))")

    # host-app behaviour, not GovBot: /auth/me answers 401 on the login screen; POST /updates answers 409 when a draft exists
    errs = [e for e in errs if "status of 401" not in e and "status of 409" not in e]
    assert not errs, errs
    print("OK: widget <-> gateway flow passed, secret key never reached the browser, no JS errors")
    b.close()
