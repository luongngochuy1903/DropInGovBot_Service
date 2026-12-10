r"""Browser test: the widget inside the real mock app, talking to a REAL running GovBot gateway with the built-in STUB LLM
(Playwright + system Edge). The real LLM is covered by e2e_full.py.

Setup (see README): a gateway on :8100 WITHOUT GOVBOT_LLM_URL (stub), a tenant whose origin is the mock app's origin, and the
mock app started with GOVBOT_GATEWAY_URL / GOVBOT_SECRET_KEY. Then:
  C:\test\1jack\app\.venv\Scripts\python C:\test\1jack\govbot\tests\e2e_gateway.py <secret_key> [shots_dir]
Env: GOVBOT_E2E_BASE (the mock app, default http://127.0.0.1:8011), GOVBOT_E2E_GW_PORT (the gateway, default 8100).
It also proves the host's secret key never reaches the browser and that the widget sends nothing but tagged inputs.
"""
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("GOVBOT_E2E_BASE", "http://127.0.0.1:8011")
SECRET = sys.argv[1]
GW = ":" + os.environ.get("GOVBOT_E2E_GW_PORT", "8100")          # the gateway the mock app talks to
shots = Path(sys.argv[2] if len(sys.argv) > 2 else "shots")
shots.mkdir(exist_ok=True, parents=True)
MSG = "toi ten la Luong ngoc huy, toi sinh nam 2005"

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

    # 3) a real turn through the gateway (the stub LLM answers with text + table; the envelope is validated twice: gateway and widget)
    before = p.input_value("#df_full_name")
    send(MSG)
    bot_say("Gateway thử nghiệm")
    rows = [r.split("\t") for r in p.locator("govbot-widget .gb-table tbody tr").all_inner_texts()]
    assert ["Số ký tự", str(len(MSG))] in rows and ["Loại", "text"] in rows, rows
    assert p.input_value("#df_full_name") == before, "the widget must never change the host's form"
    p.screenshot(path=shots / "g01_gateway_reply.png")

    # 4) a second turn reuses the token and the session
    send("xin chào")
    p.wait_for_function("() => { const r = document.querySelector('govbot-widget').shadowRoot; return !r.querySelector('.gb-dots') && r.querySelectorAll('.m.b').length >= 3; }")

    # 5) what went over the wire
    gw = [r for r in reqs if GW in r.url and r.method == "POST"]
    paths = [r.url.split(GW)[1] for r in gw]
    assert paths[0] == "/v1/session" and paths.count("/v1/session") == 1 and paths.count("/v1/chat") == 2, paths
    for r in gw:
        assert r.headers["authorization"].startswith("Bearer gbt1."), "the widget must use the short-lived token"
    session_body = json.loads(next(r for r in gw if r.url.endswith("/v1/session")).post_data)
    assert session_body == {"locale": "vi-VN"}, session_body                                   # the widget describes nothing about the host
    chat_bodies = [json.loads(r.post_data) for r in gw if r.url.endswith("/v1/chat")]
    assert chat_bodies[0]["inputs"] == [{"type": "text", "text": MSG}], chat_bodies[0]
    assert all(sorted(c) == ["govbotSessionId", "inputs"] for c in chat_bodies), chat_bodies   # no context, no events, no form values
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
    print("OK: widget <-> gateway flow passed: tagged inputs only, secret key never reached the browser, no JS errors")
    b.close()
