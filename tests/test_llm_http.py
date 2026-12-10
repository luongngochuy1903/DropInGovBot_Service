"""The gateway talking to the LLM app (CoreGovBotLlm_Service). The LLM app is replaced by FakeCore, which replays ITS real contract:
Bearer service key, one form per session, options as strings, a non-empty userMessage, and its native output shape (text-only
blocks, a bare fill_fields action). So these tests pin the translation, not the model's quality.

The widget only shows things: of what the LLM app says, only text, questions (as text) and the values it understood (as a table)
reach the widget. A confirm block and every action are dropped, because nothing on our side applies them."""
import asyncio
import base64
import json
import re

import httpx
import pytest

from govbot.gateway.llm import LlmError, SessionLost
from govbot.gateway.llm_http import HttpLlm, translate_output
from govbot.schema import ChatRequest, Envelope
from test_gateway import Gw, ORIGIN, code  # noqa: F401  (shared helpers)

SERVICE_KEY = "svc-key-for-tests"
FORM = {"forms": [{"id": "profile", "title": "Hồ sơ", "steps": [{"step": 1, "title": "Cơ bản"}], "fields": [
    {"key": "full_name", "label": "Họ và tên", "type": "text", "required": True, "step": 1},
    {"key": "dob", "label": "Ngày sinh", "type": "date", "required": True, "step": 1, "notFuture": True},
    {"key": "gender", "label": "Giới tính", "type": "select", "required": True, "step": 1, "options": [{"value": "Nam", "label": "Nam"}, {"value": "Nữ", "label": "Nữ"}]},
    {"key": "phone", "label": "Số điện thoại", "type": "text", "required": True, "step": 1, "sensitive": True}]}]}
FIELDS = {f["key"]: f for f in FORM["forms"][0]["fields"]}
SAY = "toi ten la Luong ngoc huy, toi sinh nam 2005"


class FakeCore:
    """Mimics govbot/app.py + workflow.py of the LLM repo closely enough to test against."""

    def __init__(self):
        self.sessions, self.calls, self.n, self.fail = {}, [], 0, []     # fail: queue of (status, detail) to answer instead of working

    def transport(self):
        return httpx.MockTransport(self.handle)

    def forget_sessions(self):
        self.sessions.clear()

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        self.calls.append((request.url.path, body, request.headers.get("authorization")))
        if request.headers.get("authorization") != "Bearer " + SERVICE_KEY:
            return httpx.Response(401, json={"detail": "invalid_service_key"})
        if self.fail:
            status, detail = self.fail.pop(0)
            return httpx.Response(status, json={"detail": detail})
        return (self.init if request.url.path == "/api/v1/init" else self.chat)(body)

    def init(self, b):
        forms = (b.get("formSchemaSummary") or {}).get("forms")
        if not isinstance(forms, list) or len(forms) != 1:
            return httpx.Response(422, json={"detail": "invalid_request"})
        for f in forms[0]["fields"]:
            if not isinstance(f, (str, dict)) or (isinstance(f, dict) and any(not isinstance(o, str) for o in f.get("options", []))):
                return httpx.Response(422, json={"detail": "invalid_request"})
        self.n += 1
        sid = f"core_{self.n}"
        self.sessions[sid] = {"fields": {f["key"]: f for f in forms[0]["fields"]}}
        return httpx.Response(200, json={"sessionId": sid, "ruleVersion": "1"})

    def chat(self, b):
        s = self.sessions.get(b.get("sessionId"))
        if not s:
            return httpx.Response(404, json={"detail": "session_expired_or_unknown"})
        t = b["input"]
        atts = t.get("attachments") or []
        ok_atts = len(atts) <= 5 and all(a.get("kind") in ("image", "file") and a.get("mime") in ("image/png", "image/jpeg", "application/pdf")
                                         and isinstance(a.get("data"), str) and a["data"] for a in atts)
        if t.get("event") or "result" in t or not ok_atts or not ((t.get("userMessage") or "").strip() or atts):
            return httpx.Response(422, json={"detail": "invalid_request"})
        msg, found = t.get("userMessage") or "", {}
        for a in atts:                                         # the real service reads the file with a vision model; here the "file" is plain bytes
            msg += " " + base64.b64decode(a["data"]).decode("latin-1")
        m = re.search(r"(?:tên là|ten la) ([^,.]+)", msg)
        if m and "full_name" in s["fields"]:
            found["full_name"] = m.group(1).strip()
        m = re.search(r"sinh (?:ngày (\d\d)/(\d\d)/)?(?:năm |nam )?(\d{4})", msg)
        if m and "dob" in s["fields"]:
            found["dob"] = f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m.group(1) else m.group(3)
        if "ghost" in msg:
            found["ghost_field"] = "x"
        if found:
            blocks = [{"type": "field_proposal", "items": [{"field_key": k, "value": v, "source": "text"} for k, v in found.items()]},
                      {"type": "confirm", "text": "Đồng chí có muốn điền các giá trị vừa đề xuất vào phiếu nháp?"}]
            actions = [{"type": "fill_fields", "requiresConfirm": True}]
        else:
            blocks, actions = [{"type": "question", "text": "Đồng chí vui lòng cung cấp Họ và tên, Ngày sinh."}], []
        return httpx.Response(200, json={"output": {"blocks": blocks, "actions": actions}, "usage": {"inputTokens": 11, "outputTokens": 5}})


def make(core=None, form=FORM, key=SERVICE_KEY, **kw):
    core = core or FakeCore()
    llm = HttpLlm("http://core.test", key, transport=core.transport())
    g = Gw(llm=llm, **kw)
    if form is not None:
        g.store.set_form_schema(g.tenant.id, form)          # registered by an admin; the widget never sends it
    return core, llm, g


def turn(g, tok, sid, text=SAY, **kw):
    r = g.chat(tok, sid, text, **kw)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ init
def test_session_start_sends_the_llm_app_exactly_what_it_accepts():
    core, _, g = make(blocks=["text", "table"])
    g.session(g.token())
    path, body, auth = core.calls[0]
    assert path == "/api/v1/init" and auth == "Bearer " + SERVICE_KEY
    assert body["tenantId"] == g.tenant.id and body["locale"] == "vi-VN" and body["rules"]
    assert body["outputCatalogue"] == ["text", "question", "field_proposal", "confirm"]          # its own blocks, whatever the tenant allows
    (form,) = body["formSchemaSummary"]["forms"]
    assert form["id"] == "profile"
    assert next(f for f in form["fields"] if f["key"] == "gender")["options"] == ["Nam", "Nữ"]   # objects flattened to strings
    assert next(f for f in form["fields"] if f["key"] == "dob")["notFuture"] is True
    assert all(set(f) <= {"key", "label", "type", "options", "maxLength", "minLen", "pattern", "notFuture"} for f in form["fields"])   # no sensitive/step/required


def test_a_tenant_with_no_registered_form_or_a_wrong_service_key_fails_the_session_cleanly():
    _, _, g = make(form=None)
    r = g.client.post("/v1/session", json={}, headers=g.h(g.token()))
    assert (r.status_code, code(r)) == (502, "llm_unavailable")
    _, _, g2 = make(key="wrong-key")
    r = g2.client.post("/v1/session", json={}, headers=g2.h(g2.token()))
    assert (r.status_code, code(r)) == (502, "llm_unavailable")


def test_without_a_registered_form_the_gateway_sends_no_app_description_at_all():
    class Lenient(FakeCore):                      # an LLM app whose knowledge base already holds the host app
        def init(self, b):
            self.n += 1
            return httpx.Response(200, json={"sessionId": f"core_{self.n}", "ruleVersion": "x"})
    core, _, g = make(core=Lenient(), form=None)
    tok = g.token()
    g.session(tok)
    assert "formSchemaSummary" not in core.calls[0][1]
    assert turn(g, tok, g.session(tok), "xin chào")          # and chat still works


# ------------------------------------------------------------------ the main flow
def test_text_goes_in_tagged_and_what_the_llm_understood_comes_out_as_a_table():
    core, _, g = make()
    tok = g.token()
    sid = g.session(tok)
    env = turn(g, tok, sid)
    Envelope.model_validate(env)
    assert [b["type"] for b in env["blocks"]] == ["table"]                       # the confirm block is dropped, nothing is waiting for a decision
    table = env["blocks"][0]
    assert table["title"] == "Thông tin tôi đọc được" and table["columns"] == ["Trường", "Giá trị"]
    assert table["rows"] == [["Họ và tên", "Luong ngoc huy"], ["Ngày sinh", "2005"]]       # labels, not field keys
    assert "actions" not in env
    path, body, _ = core.calls[-1]
    assert path == "/api/v1/chat" and body["input"]["userMessage"] == SAY
    assert body["input"]["context"] == {"screen": "", "currentValues": {}, "missingRequired": []} and "event" not in body["input"]
    assert body["requiredOutputSchema"]["properties"]["actions"]["items"]["properties"]["type"] == {"const": "fill_fields"}


def test_a_question_and_a_plain_answer_come_out_as_text():
    core, _, g = make()
    tok = g.token()
    sid = g.session(tok)
    env = turn(g, tok, sid, "xin chào")
    assert [b["type"] for b in env["blocks"]] == ["text"] and "Họ và tên" in env["blocks"][0]["text"]


def test_several_text_parts_become_one_message_for_the_llm_app():
    core, _, g = make()
    tok = g.token()
    sid = g.session(tok)
    r = g.chat(tok, sid, inputs=[{"type": "text", "text": "toi ten la Luong ngoc huy"}, {"type": "text", "text": "sinh nam 2005"}])
    assert r.status_code == 200
    assert core.calls[-1][1]["input"]["userMessage"] == "toi ten la Luong ngoc huy\nsinh nam 2005"


def test_a_field_the_tenant_never_registered_is_not_shown():
    core, _, g = make()
    tok = g.token()
    sid = g.session(tok)
    env = turn(g, tok, sid, "toi ten la Huy ghost")
    rows = [r for b in env["blocks"] if b["type"] == "table" for r in b["rows"]]
    assert all(r[0] != "ghost_field" for r in rows) and rows


def test_a_tenant_without_the_table_block_gets_the_same_information_as_text():
    core, _, g = make(blocks=["text"])
    tok = g.token()
    sid = g.session(tok)
    env = turn(g, tok, sid)
    assert [b["type"] for b in env["blocks"]] == ["text"]
    assert "Họ và tên: Luong ngoc huy" in env["blocks"][0]["text"] and "Ngày sinh: 2005" in env["blocks"][0]["text"]


# ------------------------------------------------------------------ failures and recovery
def test_a_forgotten_llm_session_is_rebuilt_transparently_and_remembered():
    core, _, g = make()
    tok = g.token()
    sid = g.session(tok)
    core.forget_sessions()                                            # the LLM app restarted
    env = turn(g, tok, sid)
    assert env["blocks"][0]["type"] == "table"
    assert [p for p, _, _ in core.calls].count("/api/v1/init") == 2
    row = g.audit("chat")[0]
    assert row["status"] == "ok" and row["detail"]["reinit"] is True
    assert g.store.get_session(sid).llm_session_id == "core_2"
    turn(g, tok, sid)
    assert [p for p, _, _ in core.calls].count("/api/v1/init") == 2   # not rebuilt again


def test_a_gateway_restart_is_survivable_because_the_init_request_is_stored():
    core, llm, g = make()
    tok = g.token()
    sid = g.session(tok)
    llm._sessions.clear()                                             # a new gateway process has no memory of LLM sessions
    assert turn(g, tok, sid)["blocks"][0]["type"] == "table"
    assert g.audit("chat")[0]["detail"]["reinit"] is True


def test_a_race_conflict_is_retried_once_then_reported():
    core, _, g = make()
    tok = g.token()
    sid = g.session(tok)
    core.fail = [(409, "session_changed_refresh_context")]
    assert turn(g, tok, sid)["blocks"][0]["type"] == "table"
    core.fail = [(409, "x"), (409, "x")]
    assert turn(g, tok, sid)["blocks"][0]["code"] == "llm_unavailable"


@pytest.mark.parametrize("status,detail", [(502, "llm_invalid_response"), (503, "llm_provider_error"), (504, "llm_timeout"), (422, "incompatible_output_schema"), (401, "invalid_service_key")])
def test_llm_app_errors_become_a_retryable_error_block(status, detail):
    core, _, g = make()
    tok = g.token()
    sid = g.session(tok)
    core.fail = [(status, detail)]
    env = turn(g, tok, sid)
    assert env["blocks"][0]["type"] == "error" and env["blocks"][0]["code"] == "llm_unavailable" and env["blocks"][0]["retryable"]
    assert g.audit("chat")[0]["status"] == "llm_error"


def test_an_unreachable_llm_app_fails_the_session_start():
    def boom(request):
        raise httpx.ConnectError("refused")
    g = Gw(llm=HttpLlm("http://core.test", SERVICE_KEY, transport=httpx.MockTransport(boom)))
    g.store.set_form_schema(g.tenant.id, FORM)
    r = g.client.post("/v1/session", json={}, headers=g.h(g.token()))
    assert (r.status_code, code(r)) == (502, "llm_unavailable")


# ------------------------------------------------------------------ translation details
def _upload(g, tok, sid, data, ctype="image/png", name="the.png"):
    r = g.client.post("/v1/upload", content=data, headers={**g.h(tok), "Content-Type": ctype, "X-Govbot-Session": sid, "X-Filename": name})
    assert r.status_code == 200, r.text
    return r.json()["fileId"]


PNG_CARD = bytes([0x89]) + b"PNG" + bytes([13, 10, 26, 10]) + b"toi ten la Nguyen Van An, "


def test_a_photo_reaches_the_llm_app_inline_and_comes_back_as_a_table():
    core, _, g = make(blocks=["text", "table"], inputs=["text", "image", "file"])
    tok = g.token()
    sid = g.session(tok)
    fid = _upload(g, tok, sid, PNG_CARD)
    env = turn(g, tok, sid, inputs=[{"type": "image", "fileId": fid}])          # a turn with only a photo
    (path, body, _) = core.calls[-1]
    assert path == "/api/v1/chat" and "userMessage" not in body["input"]
    (att,) = body["input"]["attachments"]
    assert att["kind"] == "image" and att["mime"] == "image/png" and att["name"] == "the.png"
    assert base64.b64decode(att["data"]) == PNG_CARD                              # the stored bytes, unchanged
    table = next(b for b in env["blocks"] if b["type"] == "table")
    assert ["Họ và tên", "Nguyen Van An"] in table["rows"]
    assert fid not in json.dumps(core.calls) and "fileId" not in json.dumps(body)   # our file ids stay ours


def test_text_and_a_pdf_in_one_turn():
    core, _, g = make(blocks=["text", "table"], inputs=["text", "image", "file"])
    tok = g.token()
    sid = g.session(tok)
    fid = _upload(g, tok, sid, b"%PDF-1.4 sinh nam 1999 ", "application/pdf", "a.pdf")
    turn(g, tok, sid, inputs=[{"type": "text", "text": "xin chào"}, {"type": "file", "fileId": fid}])
    body = core.calls[-1][1]["input"]
    assert body["userMessage"] == "xin chào" and [a["kind"] for a in body["attachments"]] == ["file"]


def test_an_expired_file_is_never_sent():
    core, _, g = make(inputs=["text", "image", "file"])
    tok = g.token()
    sid = g.session(tok)
    fid = _upload(g, tok, sid, PNG_CARD)
    with g.store._conn() as c:
        c.execute("UPDATE uploads SET expires_at=1")
    r = g.chat(tok, sid, inputs=[{"type": "image", "fileId": fid}])
    assert (r.status_code, code(r)) == (422, "invalid_request")
    assert not any(c[0] == "/api/v1/chat" for c in core.calls)


def test_translation_rules():
    some = {"type": "field_proposal", "items": [{"field_key": "full_name", "value": "Huy", "source": "text"}]}
    fill = [{"type": "fill_fields", "requiresConfirm": True}]
    # a proposal becomes a table; a confirm and the fill action are dropped
    out = translate_output({"blocks": [some, {"type": "confirm", "text": "Điền?"}], "actions": fill}, FIELDS)
    assert out == {"blocks": [{"type": "table", "title": "Thông tin tôi đọc được", "columns": ["Trường", "Giá trị"], "rows": [["Họ và tên", "Huy"]]}]}
    # nothing the LLM app asks for ever produces an action or a confirm
    only_confirm = translate_output({"blocks": [{"type": "confirm", "text": "Điền?"}], "actions": fill}, FIELDS)
    assert [b["type"] for b in only_confirm["blocks"]] == ["text"] and "actions" not in only_confirm
    # a question is plain text, with or without a field it could name
    assert translate_output({"blocks": [{"type": "question", "text": "Số điện thoại?"}], "actions": []}, FIELDS)["blocks"] == [{"type": "text", "text": "Số điện thoại?"}]
    # a proposal with only unknown fields shows nothing, and an empty answer still says something
    ghost = {"type": "field_proposal", "items": [{"field_key": "ghost", "value": "x", "source": "text"}]}
    assert translate_output({"blocks": [ghost], "actions": []}, FIELDS)["blocks"][0]["type"] == "text"
    # over-long text is cut to fit the schema instead of being rejected, and cells are bounded
    long = translate_output({"blocks": [{"type": "text", "text": "x" * 5000}], "actions": []}, FIELDS)
    assert len(long["blocks"][0]["text"]) == 2000
    wide = translate_output({"blocks": [{"type": "field_proposal", "items": [{"field_key": "full_name", "value": "y" * 900, "source": "text"}]}], "actions": []}, FIELDS)
    assert len(wide["blocks"][0]["rows"][0][1]) == 500
    Envelope.model_validate({"v": 1, "turn_id": "t", **wide})


def test_model_output_never_bypasses_the_tenants_catalogue():
    # the LLM app produces proposals regardless; a tenant that does not allow tables is protected by the translation AND the gateway check
    core, _, g = make(blocks=["text", "error"])
    tok = g.token()
    sid = g.session(tok)
    env = turn(g, tok, sid)
    assert not any(b["type"] == "table" for b in env["blocks"])


def test_the_core_never_sees_gateway_internals():
    core, _, g = make()
    tok = g.token()
    sid = g.session(tok)
    turn(g, tok, sid)
    blob = json.dumps(core.calls)
    assert tok not in blob and g.key not in blob and sid not in blob and ORIGIN not in blob       # no user token, host key, gateway session id or origin
    assert "sensitive" not in blob and "required" not in json.dumps([c for c in core.calls if c[0].endswith("init")])


def test_http_llm_requires_a_service_key():
    with pytest.raises(ValueError):
        HttpLlm("http://core.test", "")
    assert asyncio.run(HttpLlm("http://core.test", "k", transport=FakeCore().transport()).aclose()) is None


def test_chat_on_an_unknown_session_raises_session_lost_for_the_gateway_to_handle():
    llm = HttpLlm("http://core.test", SERVICE_KEY, transport=FakeCore().transport())
    req = ChatRequest.model_validate({"sessionId": "nope", "inputs": [{"type": "text", "text": "x"}], "requiredOutputSchema": {}})
    with pytest.raises(SessionLost):
        asyncio.run(llm.chat(req))
    assert issubclass(SessionLost, LlmError)
