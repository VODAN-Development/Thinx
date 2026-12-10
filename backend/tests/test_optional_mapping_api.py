"""Verify optional ETL targets through researcher-approved mapping."""

from openpyxl import Workbook

from test_dt2_mapping_api import (
    workflow,
    backend,
    approved_payload,
    post,
)

from dt2_pipeline_input import load_approved_pipeline_input


def test_all_optional_targets_through_approved_mapping(
    workflow, monkeypatch
):
    w = workflow

    optional = {
        "amount": ("Ransom.amount", 500),
        "case": ("TraffickingEvent.case_id", "SYN-001"),
        "level": ("Location.level", "city"),
        "transit": ("Location.transit_point", "MockBorder"),
        "interview": ("Location.interview_place", "MockClinic"),
        "birth": ("Location.birth_place", "MockVillage"),
        "nationality": ("Location.nationality", "Mockland"),
        "role": ("Agent.role", "Smuggler"),
        "tool": ("Agent.contact_tool", "sms"),
        "currency": ("Ransom.currency", "USD"),
        "payment": ("Ransom.payment_method", "Mobile money"),
    }

    columns = [
        "date", "place", "alias", "participant",
        *optional.keys(),
    ]

    values = [
        "2024-05", "MockTown", "MockAlias", "P001",
        *(value for _, value in optional.values()),
    ]

    workbook = Workbook()
    workbook.active.append(columns)
    workbook.active.append(values)
    workbook.save(w["path"])

    w["payload"]["columns"] = columns

    class OptionalMapper:
        def is_available(self):
            return True

        def suggest_mapping(self, columns, schema, model=None):
            assert set(columns) == set(optional)

            return {
                "mapping": {
                    source: target
                    for source, (target, _) in optional.items()
                },
                "transformations": {},
            }

    monkeypatch.setattr(
        w["module"], "SmartMapper", OptionalMapper
    )

    payload = approved_payload(w)

    assert len(payload["mapping"]) == 15

    response = post(w, "/api/apply-mapping", payload)

    assert response.status_code == 200, response.get_json()

    record_id = response.get_json()["decision_record_id"]

    result = load_approved_pipeline_input(
        w["workspace"], record_id, w["researcher_id"]
    )

    assert result["rows"] == [{
        "TraffickingEvent.date": "2024-05",
        "Location.name": "MockTown",
        "Agent.alias": "MockAlias",
        "Interviewee.id": "P001",
        **{
            target: value
            for target, value in optional.values()
        },
    }]
