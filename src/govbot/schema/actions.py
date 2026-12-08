"""Things GovBot can ask the host app to do (through the host's adapter)."""
import re
from typing import Annotated, Literal, Union, get_args

from pydantic import Field, field_validator

from .common import KEY_PATTERN, FieldValue, Key, Strict


class ActionBase(Strict):
    id: Key
    requires_confirm: bool = False


class FillFields(ActionBase):
    """Write values into the form. Always needs the user's confirmation."""

    type: Literal["fill_fields"]
    requires_confirm: Literal[True] = True
    form_id: Key
    values: dict[str, FieldValue] = Field(min_length=1, max_length=100)

    @field_validator("values")
    @classmethod
    def _keys_are_field_keys(cls, v):
        bad = [k for k in v if not re.match(KEY_PATTERN, k)]
        if bad:
            raise ValueError(f"invalid field keys: {bad}")
        return v


class GotoStep(ActionBase):
    type: Literal["goto_step"]
    form_id: Key
    step: int = Field(ge=1)


class FocusField(ActionBase):
    type: Literal["focus_field"]
    form_id: Key
    field_key: Key


class SubmitForm(ActionBase):
    """Submit the form. Always needs the user's confirmation."""

    type: Literal["submit_form"]
    requires_confirm: Literal[True] = True
    form_id: Key


class Navigate(ActionBase):
    type: Literal["navigate"]
    screen: Key


class OpenUrl(ActionBase):
    """Open an external page. The gateway additionally checks the host's URL allowlist."""

    type: Literal["open_url"]
    requires_confirm: Literal[True] = True
    url: str = Field(pattern=r"^https://\S+$", max_length=500)


ACTION_CLASSES = [FillFields, GotoStep, FocusField, SubmitForm, Navigate, OpenUrl]
ACTION_TYPES = {get_args(c.model_fields["type"].annotation)[0]: c for c in ACTION_CLASSES}

Action = Annotated[Union[tuple(ACTION_CLASSES)], Field(discriminator="type")]
