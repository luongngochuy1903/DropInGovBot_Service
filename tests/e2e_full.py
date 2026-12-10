r"""FULL flow in a real browser: widget -> mock app -> GovBot gateway -> the real LLM service (CoreGovBotLlm_Service) -> a real model.

Needs four processes (scripts/full_flow.sh starts them): the LLM service on :8010, the gateway on :8100 with GOVBOT_LLM_URL,
GOVBOT_LLM_SERVICE_KEY and a registered form for the tenant, the mock app on :8011 with GOVBOT_GATEWAY_URL / GOVBOT_SECRET_KEY. Then:
  set E2E_SECRETS=<host secret key>,<llm service key>,<llm api key>     (only used to prove none of them reaches the browser)
  C:\test\1jack\app\.venv\Scripts\python C:\test\1jack\govbot\tests\e2e_full.py [shots_dir]
The model's wording varies from run to run, so this checks structure and the extracted values, not exact sentences.
The widget only shows what the LLM understood; nothing is written to the mock app (that is the LLM side's job, not ours).
"""
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("GOVBOT_E2E_BASE", "http://127.0.0.1:8011")
SECRETS = [s for s in os.environ.get("E2E_SECRETS", "").split(",") if s]
shots = Path(sys.argv[1] if len(sys.argv) > 1 else "shots")
shots.mkdir(exist_ok=True, parents=True)
MSG = "toi ten la Luong ngoc huy, toi sinh nam 2005"

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge", headless=True)
    p = b.new_page(viewport={"width": 700, "height": 900})
    errs, reqs, bodies = [], [], []
    p.on("pageerror", lambda e: errs.append(str(e)))
    p.on("console", lambda m: m.type == "error" and errs.append(m.text))
    p.on("request", lambda r: reqs.append(r))
    p.on("response", lambda r: bodies.append((r.url, r.text())) if r.ok else None)

    def wait_bot_messages(n, timeout=90000):
        p.wait_for_function("n => { const r = document.querySelector('govbot-widget').shadowRoot; return !r.querySelector('.gb-dots') && r.querySelectorAll('.m.b').length >= n; }", arg=n, timeout=timeout)   # not while 'typing...' shows

    p.goto(BASE)
    p.wait_for_selector(".login")
    p.fill("#lg_u", "moi"); p.click("[data-act=login]")
    p.wait_for_selector(".cta"); p.click(".cta")
    p.wait_for_selector("#screen .fab"); p.click("#screen .fab")
    p.wait_for_selector("#fbody")
    p.click("govbot-widget .fab")
    wait_bot_messages(1, 10000)                                   # the local greeting

    # 1) free text -> the real model understands it -> the answer is shown as a table; the form is untouched
    before = p.input_value("#df_full_name")
    p.fill("govbot-widget input[name=q]", MSG)
    p.press("govbot-widget input[name=q]", "Enter")
    wait_bot_messages(2)
    p.screenshot(path=shots / "f01_answer.png")
    table = p.locator("govbot-widget .gb-table")
    reply = p.evaluate("[...document.querySelectorAll('govbot-widget')][0].shadowRoot.querySelectorAll('.m.b')[1].innerText")
    print("bot reply:", reply.replace("\n", " | "))
    assert table.count() >= 1, "expected a table of what the model understood; got: " + reply
    rows = [r.split("\t") for r in p.locator("govbot-widget .gb-table tbody tr").all_inner_texts()]
    print("table rows:", rows)
    assert any("luong ngoc huy" in r[1].lower() or "lương ngọc huy" in r[1].lower() for r in rows), rows
    assert p.input_value("#df_full_name") == before, "the widget must never change the host's form"

    # 2) what went over the wire: tagged inputs only, and the browser never talked to the LLM service
    chat = [r for r in reqs if r.url.endswith("/v1/chat")]
    assert chat and '"inputs":[{"type":"text"' in chat[0].post_data.replace(" ", ""), chat[0].post_data
    hosts = {r.url.split("/")[2] for r in reqs}
    print("hosts contacted by the browser:", sorted(hosts))
    assert not [h for h in hosts if h.endswith(":8010")], "the browser must never call the LLM service"

    # 3) no secret reached the browser
    for r in reqs:
        for s in SECRETS:
            assert s not in r.url and s not in str(r.headers) and s not in (r.post_data or ""), r.url
    for url, body in bodies:
        for s in SECRETS:
            assert s not in body, url
    for s in SECRETS:
        assert s not in p.content()

    errs = [e for e in errs if "status of 401" not in e and "status of 409" not in e]
    assert not errs, errs
    print("OK: full flow passed (widget -> app -> gateway -> LLM service -> model), nothing executed by the widget, no secret reached the browser")
    b.close()
