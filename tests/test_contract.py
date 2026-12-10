"""Contract tests: every valid fixture passes, every invalid one is rejected, schemas are not stale."""
import json

import pytest
from pydantic import ValidationError

from govbot import fixtures
from govbot.schema import (BLOCK_TYPES, LLM_BLOCKS, ChatRequest, ChatResponse, Envelope, InitRequest, InitResponse,
                           LlmOutput, build_output_model, output_json_schema)
from govbot.schema import export

VALID = fixtures.load("valid")
INVALID = fixtures.load("invalid")


@pytest.mark.parametrize("name", VALID)
def test_valid_fixture_passes(name):
    Envelope.model_validate(VALID[name])


@pytest.mark.parametrize("name", INVALID)
def test_invalid_fixture_is_rejected(name):
    with pytest.raises(ValidationError):
        Envelope.model_validate(INVALID[name]["envelope"])


def test_the_widget_only_has_display_blocks_and_every_one_has_a_fixture():
    assert set(BLOCK_TYPES) == {"text", "table", "status", "error"}
    assert set(LLM_BLOCKS) == {"text", "table"}                       # what the LLM is asked for; status and error come from GovBot
    assert {b["type"] for e in VALID.values() for b in e["blocks"]} == set(BLOCK_TYPES)


def test_fixture_envelopes_round_trip():
    for e in VALID.values():
        env = Envelope.model_validate(e)
        assert Envelope.model_validate(env.model_dump(mode="json")) == env


def test_llm_output_has_no_envelope_fields_and_no_actions():
    out = {"blocks": [{"type": "text", "text": "hi"}]}
    LlmOutput.model_validate(out)
    for extra in ({"turn_id": "x"}, {"actions": []}):                  # the LLM may not set gateway fields, and nothing runs in the widget
        with pytest.raises(ValidationError):
            LlmOutput.model_validate({**out, **extra})


def test_limits_on_sizes():
    one = lambda b: Envelope.model_validate({"v": 1, "turn_id": "t", "blocks": b})   # noqa: E731
    one([{"type": "text", "text": "x" * 2000}])
    with pytest.raises(ValidationError):
        one([{"type": "text", "text": "x" * 2001}])
    with pytest.raises(ValidationError):
        one([{"type": "text", "text": "x"}] * 21)
    one([{"type": "table", "columns": ["c"] * 12, "rows": [["v"] * 12] * 100}])
    with pytest.raises(ValidationError):
        one([{"type": "table", "columns": ["c"] * 13}])
    with pytest.raises(ValidationError):
        one([{"type": "table", "columns": ["c"], "rows": [["v"]] * 101}])
    with pytest.raises(ValidationError):
        one([{"type": "table", "columns": ["c"], "rows": [["x" * 501]]}])


def test_restricted_output_only_allows_listed_blocks():
    model = build_output_model(["text"])
    model.model_validate({"blocks": [{"type": "text", "text": "hi"}]})
    with pytest.raises(ValidationError):
        model.model_validate({"blocks": [{"type": "table", "columns": ["a"]}]})
    assert "table" not in json.dumps(output_json_schema(["text"]))
    assert "table" in json.dumps(output_json_schema(["text", "table"]))
    build_output_model(["table"]).model_validate({"blocks": [{"type": "table", "columns": ["a"]}]})


def test_restricted_output_rejects_unknown_block_names():
    for bad in (["text", "html"], ["text", "confirm"], []):          # "confirm" existed in an older version
        with pytest.raises(ValueError):
            build_output_model(bad)


def test_llm_contract_wire_format_is_camel_case_with_tagged_inputs():
    init = InitRequest(tenant_id="mockapp", rules=["Trả lời bằng tiếng Việt"], output_catalogue=["text", "table"])
    assert init.model_dump(by_alias=True)["tenantId"] == "mockapp"
    assert InitResponse.model_validate({"sessionId": "sess_1", "ruleVersion": "1"}).session_id == "sess_1"
    req = ChatRequest.model_validate({
        "sessionId": "sess_1",
        "inputs": [{"type": "text", "text": "toi ten la Luong ngoc huy, toi sinh nam 2005"}],
        "requiredOutputSchema": output_json_schema(["text", "table"]),
    })
    assert req.inputs[0].type == "text"
    assert req.model_dump(by_alias=True)["inputs"] == [{"type": "text", "text": "toi ten la Luong ngoc huy, toi sinh nam 2005"}]
    assert ChatResponse.model_validate({"output": {"blocks": []}, "usage": {"inputTokens": 1, "outputTokens": 2}}).usage.output_tokens == 2
    with pytest.raises(ValidationError):
        InitRequest(tenant_id="mockapp", output_catalogue=["html"])


@pytest.mark.parametrize("bad", [
    {"sessionId": "s", "inputs": [], "requiredOutputSchema": {}},                                                 # at least one part
    {"sessionId": "s", "inputs": [{"type": "text", "text": ""}], "requiredOutputSchema": {}},                      # empty text
    {"sessionId": "s", "inputs": [{"type": "voice", "ref": "x"}], "requiredOutputSchema": {}},                     # a tag that does not exist yet
    {"sessionId": "s", "inputs": [{"type": "text", "text": "x", "html": "<b>"}], "requiredOutputSchema": {}},      # unknown property
    {"sessionId": "s", "inputs": [{"type": "text", "text": "x"}]},                                                  # requiredOutputSchema is mandatory
    {"sessionId": "s", "input": {"userMessage": "x"}, "requiredOutputSchema": {}},                                  # the old untagged shape
])
def test_chat_requests_that_break_the_contract_are_rejected(bad):
    with pytest.raises(ValidationError):
        ChatRequest.model_validate(bad)


def test_exported_json_schemas_are_up_to_date():
    assert export.main(["--check"]) == 0
