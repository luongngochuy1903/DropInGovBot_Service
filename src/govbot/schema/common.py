"""Shared building blocks for every schema model."""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    """Unknown keys are rejected: the LLM may not invent properties."""

    model_config = ConfigDict(extra="forbid")


# identifiers (form ids, field keys, action ids, screens): letters, digits, _ . -
KEY_PATTERN = r"^[A-Za-z][A-Za-z0-9_.\-]{0,63}$"
Key = Annotated[str, Field(pattern=KEY_PATTERN)]

# a field value is one string, or a list of strings for multi-select fields
FieldValue = Annotated[str, Field(max_length=2000)] | Annotated[list[Annotated[str, Field(max_length=500)]], Field(max_length=50)]
