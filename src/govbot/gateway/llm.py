"""The gateway's view of the LLM app: the two mandatory APIs, POST /api/v1/init and POST /api/v1/chat.

StubLlm answers with canned blocks and no network, so the gateway runs and is tested without an LLM.
HttpLlm (llm_http.py) implements the same two methods against the real LLM app; nothing else in the gateway changes.
"""
import secrets
from typing import Protocol

from ..schema import ChatRequest, ChatResponse, InitRequest, InitResponse
from ..schema.llm_contract import Usage


class LlmError(Exception):
    """The LLM app failed (down, slow, refused our key, returned something unusable). The message never contains user content."""


class SessionLost(LlmError):
    """The LLM app no longer knows this session (expired, restarted). The gateway re-creates it from the stored init request and retries once."""


class LlmClient(Protocol):
    async def init(self, req: InitRequest) -> InitResponse: ...
    async def chat(self, req: ChatRequest, files: dict | None = None) -> ChatResponse: ...
    # `files` ({file_id: Upload with bytes}) is passed only on turns that carry image/file parts, and only to clients with supports_attachments = True


class StubLlm:
    """Deterministic stand-in for the LLM app. It does not understand language; it only proves the pipeline works."""

    supports_attachments = True            # it only counts them; a real LLM app must be able to read them before this is True for it

    async def init(self, req: InitRequest) -> InitResponse:
        return InitResponse(session_id="stub_" + secrets.token_hex(8), rule_version="stub-1")

    async def chat(self, req: ChatRequest, files: dict | None = None) -> ChatResponse:
        chars = sum(len(p.text) for p in req.inputs if p.type == "text")
        blocks = [
            {"type": "text", "text": "[Gateway thử nghiệm] Tôi đã nhận được nội dung đồng chí gửi. Chưa nối với trợ lý AI thật."},
            {"type": "table", "title": "Những gì gateway nhận được", "columns": ["Mục", "Giá trị"],
             "rows": [["Số phần nội dung", str(len(req.inputs))], ["Loại", ", ".join(dict.fromkeys(p.type for p in req.inputs))], ["Số ký tự", str(chars)]]},
        ]
        return ChatResponse(output={"blocks": blocks}, usage=Usage(input_tokens=0, output_tokens=0))
