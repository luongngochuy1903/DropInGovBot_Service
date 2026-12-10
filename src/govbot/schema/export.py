"""Export the JSON Schemas (source of truth stays in the Pydantic models).

    python -m govbot.schema.export          # (re)write src/govbot/schema/json/*.json
    python -m govbot.schema.export --check  # exit 1 if the committed files are stale
"""
import json
import sys
from pathlib import Path

from .envelope import Envelope, LlmOutput
from .llm_contract import ChatRequest, ChatResponse, InitRequest, InitResponse

OUT = Path(__file__).parent / "json"


def schemas() -> dict[str, dict]:
    return {
        "envelope": Envelope.model_json_schema(),
        "llm_output": LlmOutput.model_json_schema(),
        "llm_init_request": InitRequest.model_json_schema(),
        "llm_init_response": InitResponse.model_json_schema(),
        "llm_chat_request": ChatRequest.model_json_schema(),
        "llm_chat_response": ChatResponse.model_json_schema(),
    }


def render(schema: dict) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = []
    for name, schema in schemas().items():
        path = OUT / f"{name}.schema.json"
        text = render(schema)
        if check:
            if not path.exists() or json.loads(path.read_text("utf-8")) != schema:
                stale.append(path.name)
        else:
            OUT.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            print("wrote", path)
    if stale:
        print("stale schema files:", ", ".join(stale), "- run: python -m govbot.schema.export")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
