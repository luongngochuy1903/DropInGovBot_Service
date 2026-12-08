"""The gateway's view of the LLM app: the two mandatory APIs, POST /api/v1/init and POST /api/v1/chat.

M2 ships only StubLlm (canned replies, no network) so the whole gateway can be built and tested first.
M3 adds an HTTP client that implements the same two methods; nothing else in the gateway changes.
"""
import secrets
from typing import Protocol

from ..schema import ChatRequest, ChatResponse, InitRequest, InitResponse
from ..schema.llm_contract import Usage


class LlmClient(Protocol):
    async def init(self, req: InitRequest) -> InitResponse: ...
    async def chat(self, req: ChatRequest) -> ChatResponse: ...


class StubLlm:
    """Deterministic stand-in for the LLM app. It does not understand language; it only proves the pipeline works."""

    async def init(self, req: InitRequest) -> InitResponse:
        return InitResponse(session_id="stub_" + secrets.token_hex(8), rule_version="stub-1")

    async def chat(self, req: ChatRequest) -> ChatResponse:
        i = req.input
        ev = i.event
        if ev and ev.type == "confirm":
            blocks = [{"type": "text", "text": "Đã hủy, tôi chưa thay đổi gì trong hồ sơ."}]
        elif ev and ev.type == "action_result":
            ok = all(r.ok for r in ev.results)
            blocks = [{"type": "text", "text": "Đã thực hiện xong." if ok else "Chưa thực hiện được, đồng chí kiểm tra lại giúp."}]
        else:
            missing = i.context.missing_required
            note = f"Hồ sơ còn thiếu {len(missing)} trường bắt buộc." if missing else "Hồ sơ đã đủ các trường bắt buộc."
            blocks = [
                {"type": "text", "text": f"[Gateway thử nghiệm] Tôi đã nhận tin nhắn ({len(i.user_message)} ký tự). {note} Trợ lý AI thật sẽ được nối ở bước M3."},
                {"type": "choice", "prompt": "Đồng chí muốn làm gì?", "options": [{"value": "progress", "label": "Xem tiến độ"}, {"value": "fill", "label": "Điền hồ sơ"}]},
            ]
        return ChatResponse(output={"blocks": blocks, "actions": []}, usage=Usage(input_tokens=0, output_tokens=0))
