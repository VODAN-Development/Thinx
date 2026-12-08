import pytest

from dt2_mandatory_mapping import (
    validate_mandatory_mapping,
    merge_ai_mapping,
    MANDATORY_TARGETS,
)
from dt2_schema_draft import DRAFT_CDM_SCHEMA


COLUMNS = ["date", "place", "alias", "participant", "amount"]


@pytest.fixture
def decisions():
    return {
        "incident_date": {
            "source": "date",
            "target": "TraffickingEvent.date",
        },
        "incident_location": {
            "source": "place",
            "target": "Location.name",
        },
        "trafficker": {
            "source": "alias",
            "target": "Agent.alias",
        },
        "interviewee_number": {
            "source": "participant",
            "target": "Interviewee.id",
        },
    }


def validate(decisions, **kwargs):
    options = {
        "researcher_approved": True,
        "date_kind": "event",
    }
    options.update(kwargs)
    return validate_mandatory_mapping(
        decisions, COLUMNS, **options
    )


def test_valid_researcher_mapping(decisions):
    plan = validate(decisions)
    assert len(plan["fixed_mapping"]) == 4
    assert plan["remaining_columns"] == ["amount"]
    assert not plan["warnings"]


def test_researcher_approval_required(decisions):
    with pytest.raises(ValueError):
        validate(decisions, researcher_approved=False)


@pytest.mark.parametrize("concept", [
    "incident_date", "incident_location", "trafficker"
])
def test_strict_missing_mandatory_concept(decisions, concept):
    decisions[concept] = None
    with pytest.raises(ValueError):
        validate(decisions)


def test_marked_missing_concept(decisions):
    decisions["incident_date"] = None
    plan = validate(decisions, mode="marked", date_kind="unknown")
    assert "incident_date" in plan["missing_concepts"]
    assert plan["warnings"]


def test_interviewee_missing_warning(decisions):
    decisions["interviewee_number"] = None
    plan = validate(decisions)
    assert "interviewee_number" in plan["missing_concepts"]
    assert plan["warnings"]


def test_interviewee_configurable_requirement(decisions):
    decisions["interviewee_number"] = None
    with pytest.raises(ValueError):
        validate(decisions, require_interviewee=True)


def test_interview_date_requires_approval(decisions):
    with pytest.raises(ValueError):
        validate(decisions, date_kind="interview")


def test_approved_interview_date_stand_in(decisions):
    plan = validate(
        decisions,
        date_kind="interview",
        interview_date_approved=True,
    )
    assert plan["date_kind"] == "interview"
    assert plan["interview_date_approved"] is True


def test_unknown_date_semantics_rejected(decisions):
    with pytest.raises(ValueError):
        validate(decisions, date_kind="unknown")


def test_missing_decision_rejected(decisions):
    del decisions["trafficker"]
    with pytest.raises(ValueError):
        validate(decisions)


def test_wrong_target_rejected(decisions):
    decisions["trafficker"]["target"] = "Interviewee.id"
    with pytest.raises(ValueError):
        validate(decisions)


def test_unknown_source_rejected(decisions):
    decisions["trafficker"]["source"] = "nonexistent"
    with pytest.raises(ValueError):
        validate(decisions)


def test_duplicate_source_rejected(decisions):
    decisions["trafficker"]["source"] = "place"
    with pytest.raises(ValueError):
        validate(decisions)


def test_ai_maps_remaining_columns(decisions):
    plan = validate(decisions)
    result = merge_ai_mapping(plan, {"amount": "Ransom.amount"})
    assert result["date"] == "TraffickingEvent.date"
    assert result["amount"] == "Ransom.amount"


def test_ai_cannot_override_researcher(decisions):
    plan = validate(decisions)
    with pytest.raises(ValueError):
        merge_ai_mapping(plan, {"date": "Ransom.amount"})


def test_ai_cannot_assign_reserved_target(decisions):
    plan = validate(decisions)
    with pytest.raises(ValueError):
        merge_ai_mapping(plan, {"amount": "Agent.name"})


def test_ai_cannot_guess_missing_mandatory_concept(decisions):
    decisions["trafficker"] = None
    plan = validate(decisions, mode="marked")
    with pytest.raises(ValueError):
        merge_ai_mapping(plan, {"alias": "Agent.alias"})


def test_neutral_interviewee_schema():
    fields = {
        field["name"]
        for field in DRAFT_CDM_SCHEMA["Interviewee"]["fields"]
    }
    assert fields == {"id"}


def test_mandatory_targets_exist_in_schema():
    targets = {
        f"{entity}.{field['name']}"
        for entity, definition in DRAFT_CDM_SCHEMA.items()
        for field in definition["fields"]
    }

    for mandatory_targets in MANDATORY_TARGETS.values():
        assert mandatory_targets <= targets
