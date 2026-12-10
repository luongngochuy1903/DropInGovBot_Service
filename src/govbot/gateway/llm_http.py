"""HTTP client for the LLM app (CoreGovBotLlm_Service) and the translation layer between ITS shapes and OURS.

The LLM app has its own native contract (see its docs/core-ai.vi.md):
  - auth:    Authorization: Bearer <GOVBOT_SERVICE_KEY>
  - init:    (today) ONE form; we send it only if the tenant registered one, else none (the LLM's knowledge base should hold it). Options as plain strings, optional maxLength / minLen / pattern / notFuture
  - chat:    userMessage (we join our text input parts into it)
  - output:  blocks text|question|field_proposal|confirm carrying only `text` / `items`, and a bare
             {type:"fill_fields", requiresConfirm:true} action.

GovBot's widget never executes anything, so this module keeps only what can be SHOWN:
  text -> text,   question -> text,   field_proposal -> a table of what the LLM understood (field | value).
`confirm` blocks and every action are dropped: nothing is waiting to be confirmed, because nothing is applied by us. Changing the
host app is the LLM side's job (its knowledge of the host's API); until it does, the user sees what was understood, nothing more.
The gateway validates the TRANSLATED output against the per-turn schema, so nothing the LLM app says reaches the widget unchecked.
"""
import base64
import logging
import re

import httpx

from ..schema import ChatRequest, ChatResponse, InitRequest, InitResponse
from ..schema.llm_contract import Usage
from .llm import LlmError, SessionLost

log = logging.getLogger("govbot.gateway")

NATIVE_BLOCKS = ("text", "question", "field_proposal", "confirm")      # what the LLM app can produce today
PROPOSAL_TITLE = "Thông tin tôi đọc được"
PROPOSAL_COLUMNS = ["Trường", "Giá trị"]


# ------------------------------------------------------------------ requests: ours -> theirs
def _option_values(options) -> list[str]:
    out = []
    for o in options or []:
        v = o.get("value") if isinstance(o, dict) else o
        if isinstance(v, str) and v:
            out.append(v)
    return out


def native_field(f: dict) -> dict:
    """One registered field -> the LLM app's FormField. Unknown or invalid extras are dropped rather than forwarded."""
    out = {"key": f["key"], "label": str(f.get("label") or ""), "type": str(f.get("type") or "text")}
    opts = _option_values(f.get("options"))
    if opts:
        out["options"] = opts
    if isinstance(f.get("maxLength"), int) and f["maxLength"] >= 1:
        out["maxLength"] = f["maxLength"]
    if isinstance(f.get("minLen"), int) and f["minLen"] >= 0:
        out["minLen"] = f["minLen"]
    if isinstance(f.get("pattern"), str):
        try:
            re.compile(f["pattern"])
            out["pattern"] = f["pattern"]
        except re.error:
            pass
    if f.get("notFuture") is True:
        out["notFuture"] = True
    return out


def native_schema() -> dict:
    """requiredOutputSchema in the LLM app's own shape. It validates its output against this and answers 422 on a mismatch,
    so it must describe what it really produces; our strict schema is applied afterwards, by the gateway."""
    return {
        "type": "object", "required": ["blocks", "actions"], "additionalProperties": False,
        "properties": {
            "blocks": {"type": "array", "minItems": 1, "items": {"type": "object", "required": ["type"], "properties": {"type": {"enum": list(NATIVE_BLOCKS)}}}},
            "actions": {"type": "array", "items": {"type": "object", "required": ["type", "requiresConfirm"],
                                                    "properties": {"type": {"const": "fill_fields"}, "requiresConfirm": {"const": True}}}},
        },
    }


# ------------------------------------------------------------------ responses: theirs -> ours
def _text(s: str) -> dict:
    return {"type": "text", "text": (s or "").strip()[:2000] or "…"}


def _proposal(items: list, fields: dict[str, dict], as_table: bool) -> list[dict]:
    rows = []
    for it in items or []:
        k, v = it.get("field_key"), it.get("value")
        if not isinstance(k, str) or not isinstance(v, str) or (fields and k not in fields):
            continue                      # with a registered description, unregistered fields are not shown; without one the LLM's own knowledge decides
        rows.append([((fields.get(k) or {}).get("label") or k)[:100], v[:500]])
    if not rows:
        return []
    if as_table:
        return [{"type": "table", "title": PROPOSAL_TITLE, "columns": PROPOSAL_COLUMNS, "rows": rows[:100]}]
    return [_text(PROPOSAL_TITLE + ":\n" + "\n".join(f"• {a}: {b}" for a, b in rows))]


def translate_output(native: dict, fields: dict[str, dict], allow_table: bool = True) -> dict:
    """The LLM app's {blocks, actions} -> an LlmOutput dict (still to be validated by the caller)."""
    blocks = []
    for b in native.get("blocks") or []:
        t = b.get("type")
        if t in ("text", "question"):
            blocks.append(_text(b.get("text") or ""))
        elif t == "field_proposal":
            blocks.extend(_proposal(b.get("items"), fields, allow_table))
        # "confirm" and every action are deliberately dropped (see the module docstring)
    if not blocks:
        blocks.append(_text("Tôi chưa hiểu được thông tin nào. Đồng chí cho tôi biết thêm nhé."))
    return {"blocks": blocks[:20]}


# ------------------------------------------------------------------ the client
class HttpLlm:
    supports_attachments = True       # images and PDFs go inline as base64 in `attachments`; the LLM app reads them (vision model) and extracts as for typed text

    def __init__(self, base_url: str, service_key: str, timeout: float = 60.0, transport: httpx.AsyncBaseTransport | None = None):
        if not service_key:
            raise ValueError("the LLM app's service key is required (GOVBOT_LLM_SERVICE_KEY)")
        self._client = httpx.AsyncClient(base_url=base_url.rstrip("/"), headers={"Authorization": "Bearer " + service_key},
                                         timeout=timeout, transport=transport)
        # llm session id -> what we registered with the LLM app. In memory on purpose: after a restart chat() raises
        # SessionLost and the gateway re-creates the session from the init request it stored.
        self._sessions: dict[str, dict] = {}

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _post(self, path: str, body: dict, retry_conflict: bool = False) -> dict:
        for attempt in (0, 1):
            try:
                r = await self._client.post(path, json=body)
            except httpx.TimeoutException:
                raise LlmError("the LLM app timed out") from None
            except httpx.HTTPError:
                raise LlmError("the LLM app is unreachable") from None
            if r.status_code == 404 and path.endswith("/chat"):
                raise SessionLost("the LLM app does not know this session")
            if r.status_code == 409 and retry_conflict and attempt == 0:
                continue                                                  # two turns raced; ask again
            if r.status_code == 401:
                raise LlmError("the LLM app rejected the service key")
            if r.status_code >= 400:
                try:
                    detail = r.json().get("detail")
                except ValueError:
                    detail = None
                raise LlmError(f"the LLM app answered {r.status_code} {detail if isinstance(detail, str) else ''}".strip())
            try:
                data = r.json()
            except ValueError:
                raise LlmError("the LLM app did not return JSON") from None
            if not isinstance(data, dict):
                raise LlmError("the LLM app returned an unexpected body")
            return data
        raise LlmError("the LLM app kept answering 409")

    async def init(self, req: InitRequest) -> InitResponse:
        forms = [f for f in (req.form_schema_summary.get("forms") or []) if isinstance(f, dict) and f.get("fields")]
        body = {"tenantId": req.tenant_id, "locale": req.locale, "rules": req.rules, "outputCatalogue": list(NATIVE_BLOCKS)}
        fields: list[dict] = []
        if forms:                          # optional: the app's description normally lives in the LLM's knowledge base, not in the request
            if len(forms) > 1:
                log.warning("the LLM app handles one form per session; using the first of %d", len(forms))
            fields = [native_field(f) for f in forms[0]["fields"] if isinstance(f, dict) and f.get("key")]
            body["formSchemaSummary"] = {"forms": [{"id": forms[0].get("id") or "form", "fields": fields}]}
        data = await self._post("/api/v1/init", body)
        sid = data.get("sessionId")
        if not isinstance(sid, str) or not sid:
            raise LlmError("the LLM app returned no sessionId")
        self._sessions[sid] = {"fields": {f["key"]: f for f in fields}, "allow_table": "table" in req.output_catalogue}
        return InitResponse(session_id=sid, rule_version=data.get("ruleVersion"))

    async def chat(self, req: ChatRequest, files: dict | None = None) -> ChatResponse:
        st = self._sessions.get(req.session_id)
        if st is None:
            raise SessionLost("this gateway process has not initialised that LLM session")
        message = "\n".join(p.text for p in req.inputs if p.type == "text").strip()[:4000]
        attachments = []
        for p in req.inputs:
            if p.type == "text":
                continue
            up = (files or {}).get(p.file_id)
            if up is None or not up.data:
                raise LlmError("an uploaded file was not provided")
            attachments.append({"kind": up.kind, "mime": up.mime, "name": up.name, "data": base64.b64encode(up.data).decode("ascii")})
        turn = {"attachments": attachments, "context": {"screen": "", "currentValues": {}, "missingRequired": []}}
        if message:                                                       # a turn with only a photo has no userMessage
            turn["userMessage"] = message
        data = await self._post("/api/v1/chat", {"sessionId": req.session_id, "input": turn, "requiredOutputSchema": native_schema()},
                                retry_conflict=True)
        out = data.get("output")
        if not isinstance(out, dict):
            raise LlmError("the LLM app returned no output")
        usage = data.get("usage")
        return ChatResponse(output=translate_output(out, st["fields"], st["allow_table"]),
                            usage=Usage.model_validate(usage) if isinstance(usage, dict) else None)
