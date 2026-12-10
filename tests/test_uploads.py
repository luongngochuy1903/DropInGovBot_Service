"""Files and images: opt-in per tenant, uploaded as raw bytes first, referenced by id in the chat. Judged by content, scoped to one session."""
import json
import sqlite3
import time

from govbot.gateway import Store
from govbot.gateway.__main__ import main as cli
from govbot.schema import ChatResponse
from test_gateway import Gw, FakeLlm, ORIGIN, code

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"x" * 64


class ReadingLlm(FakeLlm):
    supports_attachments = True


def up(g, tok, sid, data=PNG, ctype="image/png", name="anh.png", origin=ORIGIN, **extra):
    h = {**g.h(tok, origin), "Content-Type": ctype, "X-Govbot-Session": sid, "X-Filename": name, **extra}
    return g.client.post("/v1/upload", content=data, headers=h)


def ready(**kw):
    kw.setdefault("inputs", ["text", "image", "file"])
    g = Gw(**kw)
    t, s = g.ready()
    return g, t, s


def test_a_default_tenant_accepts_text_only():
    g = Gw()
    t, s = g.ready()
    assert g.tenant.allowed_inputs == ["text"]
    r = up(g, t, s)
    assert (r.status_code, code(r)) == (403, "input_not_allowed")
    r = g.chat(t, s, inputs=[{"type": "image", "fileId": "up_0123456789abcdef"}])
    assert (r.status_code, code(r)) == (403, "input_not_allowed")
    assert g.client.post("/v1/session", json={}, headers=g.h(t)).json()["config"]["maxUploadBytes"] == 0


def test_the_session_tells_the_widget_what_it_may_send():
    g = Gw(inputs=["text", "image"])
    r = g.client.post("/v1/session", json={}, headers=g.h(g.token()))
    cfg = r.json()["config"]
    assert cfg["inputs"] == ["text", "image"] and cfg["maxUploadBytes"] == g.settings.max_upload


def test_an_upload_returns_an_id_and_the_chat_refers_to_it_never_to_bytes():
    llm = ReadingLlm()
    g, t, s = ready(llm=llm)
    r = up(g, t, s, name="..%2F..%2Fetc%2Fanh%20cccd.png")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "image" and body["mime"] == "image/png" and body["size"] == len(PNG)
    assert body["name"] == "anh cccd.png" and body["fileId"].startswith("up_")           # no folders in a display name
    r = g.chat(t, s, inputs=[{"type": "image", "fileId": body["fileId"]}, {"type": "text", "text": "đây là CCCD"}])
    assert r.status_code == 200 and r.json()["blocks"][0]["type"] == "text"
    parts = llm.chat_calls[0].inputs
    assert [p.type for p in parts] == ["image", "text"] and parts[0].file_id == body["fileId"]
    d = g.audit("upload")[0]["detail"]
    assert d == {"kind": "image", "mime": "image/png", "size": len(PNG)}                  # no name, no content
    assert g.audit("chat")[0]["detail"]["inputs"] == ["image", "text"]


def test_the_stored_bytes_are_exactly_the_uploaded_bytes_and_kept_per_session():
    g, t, s = ready()
    body = up(g, t, s, PNG).json()
    stored = g.store.get_upload(body["fileId"], s, g.tenant.id, with_data=True)
    assert stored.data == PNG and stored.size == len(PNG) and (stored.kind, stored.mime) == ("image", "image/png")
    assert g.store.get_upload(body["fileId"], "gs_other", g.tenant.id) is None            # not visible from another session
    assert g.store.upload_usage(s) == (1, len(PNG))


def test_an_image_only_turn_is_allowed():
    g, t, s = ready(llm=ReadingLlm())
    fid = up(g, t, s).json()["fileId"]
    assert g.chat(t, s, inputs=[{"type": "image", "fileId": fid}]).status_code == 200


def test_while_the_llm_cannot_read_files_the_user_is_told_plainly():
    llm = FakeLlm()                                    # supports_attachments is not set: like the real LLM app today
    g, t, s = ready(llm=llm)
    fid = up(g, t, s).json()["fileId"]
    r = g.chat(t, s, inputs=[{"type": "image", "fileId": fid}])
    assert r.status_code == 200 and "chưa đọc được" in r.json()["blocks"][0]["text"]
    assert llm.chat_calls == [] and g.audit("chat")[0]["status"] == "attachments_unsupported"


def test_pdf_and_jpeg_are_accepted_and_kinds_follow_the_content():
    g, t, s = ready(llm=ReadingLlm())
    assert up(g, t, s, JPG, "image/jpeg", "a.jpg").json()["kind"] == "image"
    assert up(g, t, s, PDF, "application/pdf", "b.pdf").json()["kind"] == "file"


def test_the_type_comes_from_the_content_not_from_what_the_client_claims():
    g, t, s = ready()
    r = up(g, t, s, b"MZ" + b"\x00" * 64, "image/png", "virus.png")                      # an executable called .png
    assert (r.status_code, code(r)) == (415, "unsupported_type")
    r = up(g, t, s, b"<html><script>alert(1)</script></html>" * 3, "image/png", "x.png")
    assert (r.status_code, code(r)) == (415, "unsupported_type")
    r = up(g, t, s, PNG, "application/pdf", "x.pdf")                                      # PNG bytes claimed to be a PDF
    assert (r.status_code, code(r)) == (415, "type_mismatch")
    assert up(g, t, s, b"", "image/png").status_code == 422
    assert up(g, t, s, b"\x89PNG", "image/png").status_code == 415                        # too short to be real


def test_only_the_allowed_kinds_are_accepted():
    g, t, s = ready(inputs=["text", "image"])
    r = up(g, t, s, PDF, "application/pdf", "b.pdf")
    assert (r.status_code, code(r)) == (403, "input_not_allowed")
    assert up(g, t, s).status_code == 200


def test_size_count_and_rate_limits():
    g, t, s = ready(settings_kw={"max_upload": 100, "session_upload_files": 2, "upload_rate_per_min": 50})
    big = PNG + b"\x00" * 100
    r = up(g, t, s, big)
    assert (r.status_code, code(r)) == (413, "payload_too_large")
    assert up(g, t, s).status_code == 200 and up(g, t, s).status_code == 200
    r = up(g, t, s)
    assert (r.status_code, code(r)) == (413, "session_upload_limit")
    g2, t2, s2 = ready(settings_kw={"upload_rate_per_min": 2})
    assert up(g2, t2, s2).status_code == 200 and up(g2, t2, s2).status_code == 200
    r = up(g2, t2, s2)
    assert (r.status_code, code(r)) == (429, "rate_limited") and "Retry-After" in r.headers


def test_a_file_id_only_works_in_the_session_that_uploaded_it():
    g, t, s = ready(llm=ReadingLlm())
    fid = up(g, t, s).json()["fileId"]
    t2 = g.token("someone-else")
    s2 = g.session(t2)
    r = g.chat(t2, s2, inputs=[{"type": "image", "fileId": fid}])
    assert (r.status_code, code(r)) == (422, "invalid_request")                          # another user, same tenant
    s_b = g.session(t)
    r = g.chat(t, s_b, inputs=[{"type": "image", "fileId": fid}])
    assert r.status_code == 422                                                           # same user, another session
    r = g.chat(t, s, inputs=[{"type": "file", "fileId": fid}])
    assert r.status_code == 422                                                           # an image id cannot be passed off as a file
    r = g.chat(t, s, inputs=[{"type": "image", "fileId": "up_ffffffffffffffff"}])
    assert r.status_code == 422
    assert up(g, t2, s).status_code == 404                                                # cannot upload into someone else's session


def test_the_wire_shape_is_strict():
    g, t, s = ready(llm=ReadingLlm())
    fid = up(g, t, s).json()["fileId"]
    for part in ({"type": "image", "fileId": fid, "mime": "image/png"}, {"type": "image", "fileId": "../../etc/passwd"},
                 {"type": "image"}, {"type": "audio", "fileId": fid}):
        assert g.chat(t, s, inputs=[part]).status_code == 422, part


def test_uploads_need_the_token_origin_and_a_session_header():
    g, t, s = ready()
    assert g.client.post("/v1/upload", content=PNG, headers={"Content-Type": "image/png", "X-Govbot-Session": s}).status_code == 401
    r = up(g, t, s, origin="http://evil.test")
    assert (r.status_code, code(r)) == (403, "origin_not_allowed")
    r = g.client.post("/v1/upload", content=PNG, headers={**g.h(t), "Content-Type": "image/png"})
    assert (r.status_code, code(r)) == (404, "session_not_found")


def test_cors_lets_the_widget_send_the_upload_headers():
    g, t, s = ready()
    r = g.client.options("/v1/upload", headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST",
                                                 "Access-Control-Request-Headers": "x-govbot-session, x-filename, authorization, content-type"})
    allowed = r.headers["access-control-allow-headers"]
    assert "x-govbot-session" in allowed and "x-filename" in allowed


def test_uploads_disappear_when_their_session_expires():
    g, t, s = ready()
    fid = up(g, t, s).json()["fileId"]
    assert g.store.get_upload(fid, s, g.tenant.id) is not None
    with g.store._conn() as c:
        c.execute("UPDATE sessions SET expires_at=?", (int(time.time()) - 1,))
        c.execute("UPDATE uploads SET expires_at=?", (int(time.time()) - 1,))
    assert g.store.get_upload(fid, s, g.tenant.id) is None
    g.store.purge_expired_sessions()
    with g.store._conn() as c:
        assert c.execute("SELECT COUNT(*) FROM uploads").fetchone()[0] == 0


def test_cli_sets_and_shows_the_allowed_inputs(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GOVBOT_DB", str(tmp_path / "g.db"))
    monkeypatch.setenv("GOVBOT_ENV_FILE", str(tmp_path / "none.env"))
    assert cli(["tenant", "add", "T", "--origin", ORIGIN]) == 0
    tid = capsys.readouterr().out.split()[2]
    assert "inputs=text " in (cli(["tenant", "list"]), capsys.readouterr().out)[1]
    assert cli(["tenant", "inputs", tid, "text,image,file"]) == 0
    cli(["tenant", "list"])
    assert "inputs=text,image,file" in capsys.readouterr().out
    assert cli(["tenant", "add", "T2", "--origin", ORIGIN, "--inputs", "image"]) == 0       # text is always included
    cli(["tenant", "list"])
    assert "inputs=text,image " in capsys.readouterr().out
    assert cli(["tenant", "inputs", tid, "text,video"]) != 0                                  # an unknown input type is refused
    cli(["tenant", "list"])
    assert "inputs=text,image,file" in capsys.readouterr().out                                # and nothing changed


def test_a_database_from_before_uploads_is_upgraded(tmp_path):
    path = str(tmp_path / "old.db")
    c = sqlite3.connect(path)
    c.executescript("""CREATE TABLE tenants (id TEXT PRIMARY KEY, name TEXT NOT NULL, allowed_blocks TEXT NOT NULL,
        rate_per_min INTEGER NOT NULL DEFAULT 120, daily_quota INTEGER NOT NULL DEFAULT 5000, active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL, form_schema TEXT NOT NULL DEFAULT '{}');
        INSERT INTO tenants VALUES('ten_old','Old','["text"]',120,5000,1,'2026-01-01','{}');""")
    c.commit(); c.close()
    s = Store(path)
    assert s.get_tenant("ten_old").allowed_inputs == ["text"]
    s.set_inputs("ten_old", ["image"])
    assert s.get_tenant("ten_old").allowed_inputs == ["text", "image"]
