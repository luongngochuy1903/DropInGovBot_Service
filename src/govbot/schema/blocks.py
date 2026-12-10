"""The blocks the GovBot UI is able to show. Anything not listed here can never reach the screen.

The widget only DISPLAYS: it never changes the host app. So a block is either something the LLM says (`text`, `table`) or a
transient notice produced by GovBot itself (`status`, `error`). New kinds of answer are added here, one class at a time.
"""
from typing import Annotated, Literal, Union, get_args

from pydantic import Field, model_validator

from .common import Strict


class TextBlock(Strict):
    """Plain message. Rendered as text only (never HTML)."""

    type: Literal["text"]
    text: str = Field(min_length=1, max_length=2000)


class TableBlock(Strict):
    """A small table: a list of records, a comparison, the values the LLM understood. Cells are plain text (never HTML)."""

    type: Literal["table"]
    title: str | None = Field(default=None, max_length=200)
    columns: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(min_length=1, max_length=12)
    rows: list[list[Annotated[str, Field(max_length=500)]]] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _rows_match_columns(self):
        for i, row in enumerate(self.rows):
            if len(row) != len(self.columns):
                raise ValueError(f"row {i} has {len(row)} cells but there are {len(self.columns)} columns")
        return self


class StatusBlock(Strict):
    type: Literal["status"]
    state: Literal["thinking", "reading_image", "transcribing"]
    text: str | None = Field(default=None, max_length=200)


class ErrorBlock(Strict):
    type: Literal["error"]
    code: Literal["llm_unavailable", "invalid_output", "rate_limited", "unauthorized", "unsupported_input", "internal"]
    message: str = Field(min_length=1, max_length=300)
    retryable: bool


BLOCK_CLASSES = [TextBlock, TableBlock, StatusBlock, ErrorBlock]
BLOCK_TYPES = {get_args(c.model_fields["type"].annotation)[0]: c for c in BLOCK_CLASSES}
LLM_BLOCKS = ("text", "table")          # what the LLM is asked to produce by default (the others come from GovBot itself)

Block = Annotated[Union[tuple(BLOCK_CLASSES)], Field(discriminator="type")]
