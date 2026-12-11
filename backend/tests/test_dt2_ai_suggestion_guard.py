import json

import pytest

from dt2_mandatory_mapping import (
    validate_mandatory_mapping,
    merge_ai_mapping,
    RESERVED_TARGETS,
)
from dt2_mapping_contract import schema_for_ai, suggest_optional_mapping
from dt2_schema_draft import DRAFT_CDM_SCHEMA
from test_dt2_mapping_api import workflow, backend
from thinx_rdf_generator import SUPPORTED_TARGETS
from utils import ai_mapper
from utils.ai_mapper import SmartMapper


DECISIONS = {
    "incident_date": {"source": "date", "target": "TraffickingEvent.date"},
    "incident_location": {"source": "place", "target": "Location.name"},
    "trafficker": {"source": "alias", "target": "Agent.alias"},
    "interviewee_number": {"source": "participant", "target": "Interviewee.id"},
}


# Plan with the four mandatory columns fixed and the given extra columns left for the AI
def make_plan(*extra):
    return validate_mandatory_mapping(
        DECISIONS,
        ["date", "place", "alias", "participant", *extra],
        researcher_approved=True,
        date_kind="event",
    )


# Mapper stub that plays the given replies in order and records every request
class ScriptedMapper:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def suggest_mapping(self, columns, schema, model=None):
        self.calls.append({"columns": list(columns), "schema": schema})
        reply = self.replies[min(len(self.calls), len(self.replies)) - 1]
        return reply if "error" in reply else {"mapping": reply}


# Targets named in a schema handed to the AI
def offered(schema):
    return {
        f"{entity}.{field['name']}"
        for entity, definition in schema.items()
        for field in definition["fields"]
    }


def test_duplicate_target_goes_to_closest_column_and_rest_reasked():
    plan = make_plan("amount_paid", "currency_code")
    mapper = ScriptedMapper(
        {"amount_paid": "Ransom.amount", "currency_code": "Ransom.amount"},
        {"currency_code": "Ransom.currency"},
    )

    suggestions, notes = suggest_optional_mapping(mapper, plan, "m")

    assert suggestions == {
        "amount_paid": "Ransom.amount",
        "currency_code": "Ransom.currency",
    }
    assert mapper.calls[1]["columns"] == ["currency_code"]
    assert "Ransom.amount" not in offered(mapper.calls[1]["schema"])
    assert any("Ransom.amount" in note for note in notes)
    merge_ai_mapping(plan, suggestions)


@pytest.mark.parametrize("bad_target", ["Victim.age", "Agent.name", "Agent.alias"])
def test_invalid_or_reserved_target_reasked(bad_target):
    plan = make_plan("amount")
    mapper = ScriptedMapper({"amount": bad_target}, {"amount": "Ransom.amount"})

    suggestions, notes = suggest_optional_mapping(mapper, plan, "m")

    assert suggestions == {"amount": "Ransom.amount"}
    assert len(mapper.calls) == 2
    assert not notes
    merge_ai_mapping(plan, suggestions)


def test_offered_targets_never_reserved():
    plan = make_plan("amount")
    mapper = ScriptedMapper({"amount": "Ransom.amount"})

    suggest_optional_mapping(mapper, plan, "m")

    assert not offered(mapper.calls[0]["schema"]) & RESERVED_TARGETS


def test_offered_targets_are_all_etl_supported():
    plan = make_plan("case")
    mapper = ScriptedMapper(
        {"case": "TraffickingEvent.id"},
        {"case": "TraffickingEvent.case_id"},
    )

    suggestions, _ = suggest_optional_mapping(mapper, plan, "m")

    targets = offered(mapper.calls[0]["schema"])
    assert targets <= SUPPORTED_TARGETS
    assert "TraffickingEvent.id" not in targets
    assert suggestions == {"case": "TraffickingEvent.case_id"}


def test_every_field_has_a_real_description():
    for entity, definition in DRAFT_CDM_SCHEMA.items():
        for field in definition["fields"]:
            assert not field["description"].startswith("Draft field"), f"{entity}.{field['name']}"


def test_schema_endpoint_sends_reserved_targets(workflow):
    response = workflow["client"].get("/api/schema", headers=workflow["headers"])

    assert response.get_json()["reserved_targets"] == sorted(RESERVED_TARGETS)


def test_case_and_spaces_in_target_tolerated():
    plan = make_plan("amount")
    mapper = ScriptedMapper({"amount": "  ransom.AMOUNT "})

    suggestions, _ = suggest_optional_mapping(mapper, plan, "m")

    assert suggestions == {"amount": "Ransom.amount"}


def test_unresolved_column_left_unmapped_after_last_round():
    plan = make_plan("amount")
    mapper = ScriptedMapper({"amount": "Victim.age"})

    suggestions, notes = suggest_optional_mapping(mapper, plan, "m", rounds=3)

    assert suggestions == {"amount": None}
    assert len(mapper.calls) == 3
    assert any("amount" in note for note in notes)
    merge_ai_mapping(plan, suggestions)


def test_error_reply_and_missing_key_reasked():
    plan = make_plan("amount", "currency")
    mapper = ScriptedMapper(
        {"error": "Invalid JSON from LLM"},
        {"amount": "Ransom.amount"},
        {"currency": "Ransom.currency"},
    )

    suggestions, _ = suggest_optional_mapping(mapper, plan, "m")

    assert suggestions == {
        "amount": "Ransom.amount",
        "currency": "Ransom.currency",
    }
    assert mapper.calls[2]["columns"] == ["currency"]


def test_null_answer_is_final():
    plan = make_plan("amount")
    mapper = ScriptedMapper({"amount": None})

    suggestions, notes = suggest_optional_mapping(mapper, plan, "m")

    assert suggestions == {"amount": None}
    assert len(mapper.calls) == 1
    assert not notes


def test_fixed_and_unknown_sources_ignored():
    plan = make_plan("amount")
    mapper = ScriptedMapper({
        "amount": "Ransom.amount",
        "date": "Ransom.currency",
        "ghost": "Ransom.payment_method",
    })

    suggestions, _ = suggest_optional_mapping(mapper, plan, "m")
    merged = merge_ai_mapping(plan, suggestions)

    assert suggestions == {"amount": "Ransom.amount"}
    assert merged["date"] == "TraffickingEvent.date"


# Response stub for requests.post inside SmartMapper
class FakeResponse:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self.body = body

    def json(self):
        return {"response": json.dumps(self.body)}


def test_mapper_sends_schema_limited_to_offered_targets(monkeypatch):
    sent = []

    def fake_post(url, json=None, **kwargs):
        sent.append(json)
        return FakeResponse(200, {"mapping": {"amount": "Ransom.amount"}})

    monkeypatch.setattr(ai_mapper.requests, "post", fake_post)
    schema = schema_for_ai()

    result = SmartMapper(host="http://stub").suggest_mapping(["amount"], schema, model="m")

    output_format = sent[0]["format"]
    column_rule = output_format["properties"]["mapping"]["properties"]["amount"]
    assert result["mapping"] == {"amount": "Ransom.amount"}
    assert set(column_rule["enum"]) == offered(schema) | {None}
    assert output_format["properties"]["mapping"]["required"] == ["amount"]
    assert sent[0]["options"]["temperature"] == 0
    assert "Victim" not in sent[0]["prompt"]
    assert "AT MOST ONE" in sent[0]["prompt"]


def test_mapper_falls_back_to_plain_json_mode(monkeypatch):
    sent = []

    def fake_post(url, json=None, **kwargs):
        sent.append(json)
        if isinstance(json["format"], dict):
            return FakeResponse(400)
        return FakeResponse(200, {"mapping": {"amount": None}})

    monkeypatch.setattr(ai_mapper.requests, "post", fake_post)

    result = SmartMapper(host="http://stub").suggest_mapping(["amount"], schema_for_ai(), model="m")

    assert [request["format"] == "json" for request in sent] == [False, True]
    assert result["mapping"] == {"amount": None}
