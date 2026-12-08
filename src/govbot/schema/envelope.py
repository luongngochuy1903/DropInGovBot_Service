"""The response envelope: what the widget receives, and (without v/turn_id/meta) what the LLM must produce."""
from collections.abc import Iterable
from typing import Annotated, Literal, Union

from pydantic import Field, create_model, model_validator

from .actions import Action
from .blocks import BLOCK_TYPES, Block, ConfirmBlock
from .common import Strict


class LlmOutput(Strict):
    """Exactly what the LLM returns. The gateway adds v, turn_id and meta."""

    blocks: list[Block] = Field(min_length=1, max_length=20)
    actions: list[Action] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _actions_are_consistent(self):
        ids = [a.id for a in self.actions]
        if len(ids) != len(set(ids)):
            raise ValueError("action ids must be unique")
        referenced = {i for b in self.blocks if isinstance(b, ConfirmBlock) for i in b.action_ids}
        unknown = referenced - set(ids)
        if unknown:
            raise ValueError(f"confirm block references unknown actions: {sorted(unknown)}")
        unasked = [a.id for a in self.actions if a.requires_confirm and a.id not in referenced]
        if unasked:
            raise ValueError(f"actions that need confirmation have no confirm block: {unasked}")
        return self


class Meta(Strict):
    confidence: float | None = Field(default=None, ge=0, le=1)
    language: str | None = Field(default=None, max_length=10)


class Envelope(LlmOutput):
    v: Literal[1]
    turn_id: str = Field(min_length=1, max_length=64)
    meta: Meta = Field(default_factory=Meta)


def build_output_model(allowed_blocks: Iterable[str] | None = None) -> type[LlmOutput]:
    """LlmOutput restricted to some block types: the basis of the per-turn requiredOutputSchema."""
    if allowed_blocks is None:
        return LlmOutput
    names = list(dict.fromkeys(allowed_blocks))
    unknown = [n for n in names if n not in BLOCK_TYPES]
    if unknown or not names:
        raise ValueError(f"unknown or empty block list: {unknown or names}")
    classes = tuple(BLOCK_TYPES[n] for n in names)
    item = classes[0] if len(classes) == 1 else Annotated[Union[classes], Field(discriminator="type")]
    return create_model("LlmOutputRestricted", __base__=LlmOutput, blocks=(list[item], Field(min_length=1, max_length=20)))


def output_json_schema(allowed_blocks: Iterable[str] | None = None) -> dict:
    """The JSON Schema sent to the LLM as requiredOutputSchema."""
    return build_output_model(allowed_blocks).model_json_schema()
