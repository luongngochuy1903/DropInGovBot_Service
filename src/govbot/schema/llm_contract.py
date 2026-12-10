"""The two mandatory APIs between GovBot BE and the LLM app: POST /api/v1/init and POST /api/v1/chat.

Wire format is camelCase (sessionId, requiredOutputSchema ...); use model_dump(by_alias=True).

Everything the user gives is sent as tagged INPUT PARTS, so a message, an uploaded file or a recording all travel the same way:
    {"inputs": [{"type": "text", "text": "tôi tên là ..., tôi sinh năm 2005"}]}
Tags today: "text", and "image" / "file" which carry only the id of a file the user uploaded to the gateway first
(POST /v1/upload); the bytes never travel inside a chat request. A new tag (voice ...) is one new class added to InputPart.
"""
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from .blocks import BLOCK_TYPES

BlockName = Literal[tuple(BLOCK_TYPES)]  # type: ignore[valid-type]


class Camel(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=to_camel, populate_by_name=True)


# ------------------------------------------------------------------ what the user sent
class TextInput(Camel):
    type: Literal["text"]
    text: str = Field(min_length=1, max_length=4000)


class ImageInput(Camel):
    type: Literal["image"]
    file_id: str = Field(pattern=r"^up_[0-9a-f]{16}$")      # issued by /v1/upload for this session


class FileInput(Camel):
    type: Literal["file"]
    file_id: str = Field(pattern=r"^up_[0-9a-f]{16}$")


InputPart = Annotated[TextInput | ImageInput | FileInput, Field(discriminator="type")]
INPUT_TYPES = ("text", "image", "file")           # what a tenant may be allowed to send; "text" is always allowed


# ------------------------------------------------------------------ POST /api/v1/init
class InitRequest(Camel):
    tenant_id: str = Field(min_length=1, max_length=64)
    locale: str = Field(default="vi-VN", max_length=10)
    rules: list[str] = Field(default_factory=list, max_length=50)   # optional house rules for the session
    form_schema_summary: dict[str, Any] = Field(default_factory=dict)   # what the tenant registered about its app (may be empty)
    output_catalogue: list[BlockName] = Field(min_length=1)


class InitResponse(Camel):
    session_id: str = Field(min_length=1, max_length=128)
    rule_version: str | None = None


# ------------------------------------------------------------------ POST /api/v1/chat
class ChatRequest(Camel):
    session_id: str = Field(min_length=1, max_length=128)
    inputs: list[InputPart] = Field(min_length=1, max_length=5)
    required_output_schema: dict[str, Any]   # JSON Schema the output must satisfy (see output_json_schema)


class Usage(Camel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


class ChatResponse(Camel):
    output: dict[str, Any]   # validated by the gateway against LlmOutput, never trusted as-is
    usage: Usage | None = None
