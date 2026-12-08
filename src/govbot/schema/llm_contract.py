"""The two mandatory APIs between GovBot BE and the LLM app: POST /api/v1/init and POST /api/v1/chat.

Wire format is camelCase (sessionId, requiredOutputSchema ...); use model_dump(by_alias=True).
"""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from .blocks import BLOCK_TYPES
from .common import FieldValue, Key

BlockName = Literal[tuple(BLOCK_TYPES)]  # type: ignore[valid-type]


class Camel(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=to_camel, populate_by_name=True)


# ------------------------------------------------------------------ POST /api/v1/init
class InitRequest(Camel):
    tenant_id: str = Field(min_length=1, max_length=64)
    locale: str = Field(default="vi-VN", max_length=10)
    rules: list[str] = Field(default_factory=list, max_length=50)   # optional house rules for the session
    form_schema_summary: dict[str, Any] = Field(default_factory=dict)
    output_catalogue: list[BlockName] = Field(min_length=1)


class InitResponse(Camel):
    session_id: str = Field(min_length=1, max_length=128)
    rule_version: str | None = None


# ------------------------------------------------------------------ POST /api/v1/chat
class Attachment(Camel):
    kind: Literal["image", "audio"]
    ref: str = Field(min_length=1, max_length=500)
    mime: str = Field(min_length=1, max_length=100)


class ChatContext(Camel):
    form_id: Key | None = None
    screen: str | None = Field(default=None, max_length=100)
    current_values: dict[str, FieldValue] = Field(default_factory=dict)
    missing_required: list[Key] = Field(default_factory=list)


class Lenient(BaseModel):
    """Input from the widget: unknown keys are dropped (never forwarded to the LLM)."""
    model_config = ConfigDict(extra="ignore", alias_generator=to_camel, populate_by_name=True)


class IssueRef(Lenient):
    field_key: str = Field(max_length=64)
    message: str = Field(max_length=300)
    step: int | None = Field(default=None, ge=1)


class ActionResult(Lenient):
    id: str = Field(min_length=1, max_length=64)
    type: str = Field(min_length=1, max_length=40)
    ok: bool
    error: str | None = Field(default=None, max_length=300)
    errors: list[IssueRef] = Field(default_factory=list, max_length=50)


class ChatEvent(Lenient):
    """Something the user did in the widget besides typing: answered a question, tapped a choice, decided on a confirm
    block, or the host reported the result of an action the user confirmed."""

    type: Literal["answer", "choice", "confirm", "action_result"]
    form_id: Key | None = None
    field_key: Key | None = None
    value: FieldValue | None = None
    decision: Literal["cancel"] | None = None
    ids: list[str] = Field(default_factory=list, max_length=10)
    results: list[ActionResult] = Field(default_factory=list, max_length=10)


class ChatInput(Camel):
    user_message: str = Field(default="", max_length=4000)
    attachments: list[Attachment] = Field(default_factory=list, max_length=5)
    event: ChatEvent | None = None
    context: ChatContext = Field(default_factory=ChatContext)


class ChatRequest(Camel):
    session_id: str = Field(min_length=1, max_length=128)
    input: ChatInput
    required_output_schema: dict[str, Any]   # JSON Schema the output must satisfy (see output_json_schema)


class Usage(Camel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


class ChatResponse(Camel):
    output: dict[str, Any]   # validated by the gateway against LlmOutput, never trusted as-is
    usage: Usage | None = None
