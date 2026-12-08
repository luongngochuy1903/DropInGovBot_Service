"""Contract tests: every valid fixture passes, every invalid one is rejected, schemas are not stale."""
import json

import pytest
from pydantic import ValidationError

from govbot import fixtures
from govbot.schema import (ACTION_TYPES, BLOCK_TYPES, ChatRequest, ChatResponse, Envelope, InitRequest, InitResponse,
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


def test_every_block_and_action_type_has_a_valid_fixture():
    blocks = {b["type"] for e in VALID.values() for b in e["blocks"]}
    actions = {a["type"] for e in VALID.values() for a in e["actions"]}
    assert blocks == set(BLOCK_TYPES), set(BLOCK_TYPES) ^ blocks
    assert actions == set(ACTION_TYPES), set(ACTION_TYPES) ^ actions


def test_fixture_envelopes_round_trip():
    for e in VALID.values():
        env = Envelope.model_validate(e)
        assert Envelope.model_validate(env.model_dump(mode="json")) == env


def test_llm_output_has_no_envelope_fields():
    out = {"blocks": [{"type": "text", "text": "hi"}], "actions": []}
    LlmOutput.model_validate(out)
    with pytest.raises(ValidationError):
        LlmOutput.model_validate({**out, "turn_id": "x"})   # the LLM must not set gateway fields


def test_restricted_output_only_allows_listed_blocks():
    model = build_output_model(["text", "question"])
    model.model_validate({"blocks": [{"type": "text", "text": "hi"}]})
    with pytest.raises(ValidationError):
        model.model_validate({"blocks": [{"type": "info_card", "title": "t", "body": "b"}]})
    schema = output_json_schema(["text"])
    assert "info_card" not in json.dumps(schema)
    assert build_output_model(["text"]).model_validate({"blocks": [{"type": "text", "text": "x"}]})


def test_restricted_output_rejects_unknown_block_names():
    with pytest.raises(ValueError):
        build_output_model(["text", "html"])
    with pytest.raises(ValueError):
        build_output_model([])


def test_llm_contract_wire_format_is_camel_case():
    init = InitRequest(tenant_id="mockapp", rules=["Trả lời bằng tiếng Việt"], output_catalogue=["text", "question"])
    assert init.model_dump(by_alias=True)["tenantId"] == "mockapp"
    assert InitResponse.model_validate({"sessionId": "sess_1", "ruleVersion": "1"}).session_id == "sess_1"
    req = ChatRequest.model_validate({
        "sessionId": "sess_1",
        "input": {"userMessage": "Tôi tên là A", "context": {"formId": "profile", "currentValues": {"full_name": ""}}},
        "requiredOutputSchema": output_json_schema(),
    })
    assert req.input.context.form_id == "profile"
    assert ChatResponse.model_validate({"output": {"blocks": []}, "usage": {"inputTokens": 1, "outputTokens": 2}}).usage.output_tokens == 2
    with pytest.raises(ValidationError):
        InitRequest(tenant_id="mockapp", output_catalogue=["html"])
    with pytest.raises(ValidationError):
        ChatRequest.model_validate({"sessionId": "s", "input": {}})      # requiredOutputSchema is mandatory


def test_exported_json_schemas_are_up_to_date():
    assert export.main(["--check"]) == 0
