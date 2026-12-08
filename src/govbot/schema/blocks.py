"""The blocks the GovBot UI is able to show. Anything not listed here can never reach the screen."""
from typing import Annotated, Literal, Union, get_args

from pydantic import Field, model_validator

from .common import FieldValue, Key, Strict


class Option(Strict):
    value: str = Field(min_length=1, max_length=200)
    label: str = Field(min_length=1, max_length=200)


class TextBlock(Strict):
    """Plain message. Rendered as text only (never HTML)."""

    type: Literal["text"]
    text: str = Field(min_length=1, max_length=2000)


class FieldItem(Strict):
    field_key: Key
    value: FieldValue
    confidence: float = Field(ge=0, le=1)
    source: Literal["text", "image", "voice", "context"]
    label: str | None = Field(default=None, max_length=200)


class FieldProposalBlock(Strict):
    """Values the bot extracted; the user reviews them before anything is written to the form."""

    type: Literal["field_proposal"]
    form_id: Key
    items: list[FieldItem] = Field(min_length=1, max_length=50)


class QuestionBlock(Strict):
    """Ask for one missing or ambiguous field, with a typed input."""

    type: Literal["question"]
    form_id: Key
    field_key: Key
    prompt: str = Field(min_length=1, max_length=500)
    input: Literal["text", "textarea", "select", "radio", "multi", "date", "month", "time", "check"]
    options: list[Option] = Field(default_factory=list, max_length=100)
    suggestions: list[str] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def _options_for_choice_inputs(self):
        if self.input in ("select", "radio", "multi") and not self.options:
            raise ValueError(f"input '{self.input}' needs options")
        return self


class ConfirmBlock(Strict):
    """Asks the user to approve one or more actions (listed by id in the envelope's actions)."""

    type: Literal["confirm"]
    title: str = Field(min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=1000)
    action_ids: list[Key] = Field(min_length=1, max_length=10)
    confirm_label: str = Field(default="Xác nhận", max_length=40)
    cancel_label: str = Field(default="Hủy", max_length=40)


class ChoiceBlock(Strict):
    """Quick-reply buttons."""

    type: Literal["choice"]
    prompt: str = Field(min_length=1, max_length=500)
    options: list[Option] = Field(min_length=2, max_length=6)


class ValidationIssue(Strict):
    field_key: Key
    step: int | None = Field(default=None, ge=1)
    message: str = Field(min_length=1, max_length=300)


class ValidationIssuesBlock(Strict):
    type: Literal["validation_issues"]
    form_id: Key
    issues: list[ValidationIssue] = Field(min_length=1, max_length=50)


class StepProgress(Strict):
    step: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=200)
    done: bool
    missing: list[Key] = Field(default_factory=list, max_length=50)


class ProgressBlock(Strict):
    type: Literal["progress"]
    form_id: Key
    completed_steps: int = Field(ge=0)
    total_steps: int = Field(ge=1)
    missing_required: list[Key] = Field(default_factory=list, max_length=100)
    steps: list[StepProgress] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _completed_within_total(self):
        if self.completed_steps > self.total_steps:
            raise ValueError("completed_steps cannot exceed total_steps")
        return self


class GuideStepBlock(Strict):
    """Points the user to the next step of the form."""

    type: Literal["guide_step"]
    form_id: Key
    step: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=200)
    instruction: str = Field(min_length=1, max_length=500)
    field_keys: list[Key] = Field(default_factory=list, max_length=50)


class InfoSource(Strict):
    title: str = Field(min_length=1, max_length=200)
    url: str | None = Field(default=None, pattern=r"^https://\S+$", max_length=500)


class InfoCardBlock(Strict):
    """Knowledge answer with its sources (used from the knowledge-base phase)."""

    type: Literal["info_card"]
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=2000)
    sources: list[InfoSource] = Field(default_factory=list, max_length=5)


class StatusBlock(Strict):
    type: Literal["status"]
    state: Literal["thinking", "reading_image", "transcribing"]
    text: str | None = Field(default=None, max_length=200)


class ErrorBlock(Strict):
    type: Literal["error"]
    code: Literal["llm_unavailable", "invalid_output", "rate_limited", "unauthorized", "unsupported_input", "internal"]
    message: str = Field(min_length=1, max_length=300)
    retryable: bool


BLOCK_CLASSES = [
    TextBlock, FieldProposalBlock, QuestionBlock, ConfirmBlock, ChoiceBlock, ValidationIssuesBlock,
    ProgressBlock, GuideStepBlock, InfoCardBlock, StatusBlock, ErrorBlock,
]
BLOCK_TYPES = {get_args(c.model_fields["type"].annotation)[0]: c for c in BLOCK_CLASSES}

Block = Annotated[Union[tuple(BLOCK_CLASSES)], Field(discriminator="type")]
