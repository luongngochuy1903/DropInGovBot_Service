"""Example envelopes: valid.json (must pass the contract) and invalid.json (must be rejected)."""
import json
from importlib.resources import files


def load(name: str) -> dict:
    return json.loads((files(__package__) / f"{name}.json").read_text(encoding="utf-8"))
