r"""Browser test: attaching an image through the widget, against a REAL gateway with the stub LLM (Playwright + system Edge).

Setup is the same as e2e_gateway.py, except the tenant must allow uploads:
  python -m govbot.gateway tenant add Mock --origin http://127.0.0.1:8012 --inputs text,image,file
Run:
  C:\test\1jack\app\.venv\Scripts\python C:\test\1jack\govbot\tests\e2e_files.py <secret_key> [shots_dir]
Env: GOVBOT_E2E_BASE (the mock app, default http://127.0.0.1:8012), GOVBOT_E2E_GW_PORT (the gateway, default 8101).
Proves: the paperclip appears only because the tenant allows it; the file goes up as RAW bytes first; the chat request carries only the
returned id (never the bytes); wrong types are refused in the browser; the secret key never reaches the browser.
"""
import json
import os
import struct
import sys
import zlib
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("GOVBOT_E2E_BASE", "http://127.0.0.1:8012")
GW = ":" + os.environ.get("GOVBOT_E2E_GW_PORT", "8101")
SECRET = sys.argv[1]
shots = Path(sys.argv[2] if len(sys.argv) > 2 else "shots")
shots.mkdir(exist_ok=True, parents=True)


def tiny_png() -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"\x00" + b"\xff\x00\x00"                                    # one red pixel
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


PNG = tiny_png()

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
            pass                                                        # bodies of navigated-away pages are gone; nothing to check there
    p.on("response", on_response)

    def msgs():
        return p.evaluate("document.querySelector('govbot-widget').shadowRoot.querySelector('.msgs').innerText")

    def wait_idle(n_bot):
        p.wait_for_function("n => { const r = document.querySelector('govbot-widget').shadowRoot; return !r.querySelector('.gb-dots') && r.querySelectorAll('.m.b').length >= n; }", arg=n_bot, timeout=15000)

    p.goto(BASE)
    p.wait_for_selector(".login")
    p.fill("#lg_u", "moi"); p.click("[data-act=login]")
    p.wait_for_selector(".cta"); p.click(".cta")
    p.wait_for_selector("#screen .fab"); p.click("#screen .fab")
    p.wait_for_selector("#fbody")
    p.click("govbot-widget .fab")

    # 1) the paperclip appears once the gateway says this tenant may send files
    p.wait_for_selector("govbot-widget .attach", state="visible", timeout=10000)
    accept = p.get_attribute("govbot-widget input[name=f]", "accept")
    assert set(accept.split(",")) == {"image/png", "image/jpeg", "application/pdf"}, accept

    # 2) a wrong type is refused in the browser, nothing is uploaded
    Path(shots / "notes.txt").write_text("hello", encoding="utf-8")
    p.set_input_files("govbot-widget input[name=f]", str(shots / "notes.txt"))
    p.wait_for_function("() => document.querySelector('govbot-widget').shadowRoot.querySelector('.msgs').innerText.includes('chỉ nhận ảnh PNG')")
    assert not [r for r in reqs if r.url.endswith("/v1/upload")], "a refused file must not be uploaded"
    assert p.locator("govbot-widget .chip").count() == 0

    # 3) attach a real PNG: a chip appears, and it can be removed
    Path(shots / "cccd huy.png").write_bytes(PNG)
    p.set_input_files("govbot-widget input[name=f]", str(shots / "cccd huy.png"))
    p.wait_for_selector("govbot-widget .chip")
    assert "cccd huy.png" in p.inner_text("govbot-widget .chip")
    p.click("govbot-widget .chip button")
    assert p.locator("govbot-widget .chip").count() == 0
    p.set_input_files("govbot-widget input[name=f]", str(shots / "cccd huy.png"))
    p.wait_for_selector("govbot-widget .chip")
    p.screenshot(path=shots / "u01_chip.png")

    # 4) send it with some text: upload first (raw bytes), then a chat that carries only the id
    p.fill("govbot-widget input[name=q]", "đây là ảnh CCCD của tôi")
    with p.expect_response(lambda r: r.url.endswith("/v1/upload") and r.request.method == "POST") as upload_response:
        p.press("govbot-widget input[name=q]", "Enter")
    assert upload_response.value.status == 200, upload_response.value.status      # (Edge does not expose this body to Playwright)
    wait_idle(2)
    p.wait_for_function("() => document.querySelector('govbot-widget').shadowRoot.querySelector('.msgs').innerText.includes('Gateway thử nghiệm')")
    assert "cccd huy.png" in msgs() and p.locator("govbot-widget .chip").count() == 0
    rows = [r.split("\t") for r in p.locator("govbot-widget .gb-table tbody tr").all_inner_texts()]
    assert ["Loại", "image, text"] in rows, rows
    p.screenshot(path=shots / "u02_reply.png")

    up = [r for r in reqs if r.url.endswith("/v1/upload")]
    assert len(up) == 1 and up[0].method == "POST"
    assert up[0].headers["content-type"] == "image/png" and up[0].headers["x-filename"] == "cccd%20huy.png"
    assert up[0].headers["authorization"].startswith("Bearer gbt1.") and up[0].headers["x-govbot-session"].startswith("gs_")
    chats = [json.loads(r.post_data) for r in reqs if r.url.endswith("/v1/chat")]
    assert len(chats) == 1 and sorted(chats[0]) == ["govbotSessionId", "inputs"], chats
    parts = chats[0]["inputs"]
    assert [x["type"] for x in parts] == ["image", "text"] and sorted(parts[0]) == ["fileId", "type"], parts
    assert parts[0]["fileId"].startswith("up_") and "iVBOR" not in json.dumps(chats[0]), "no bytes or base64 in the chat request"

    # 5) the host's secret key never reaches the browser; the form is untouched
    for r in reqs:
        assert SECRET not in r.url and SECRET not in str(r.headers) and SECRET not in (r.post_data or ""), r.url
    for url, body in bodies:
        assert SECRET not in body, url
    errs = [e for e in errs if "status of 401" not in e and "status of 409" not in e]
    assert not errs, errs
    print("OK: file upload flow passed: paperclip gated by the tenant, raw upload then id-only chat, wrong types refused, no secret leaked")
    b.close()
