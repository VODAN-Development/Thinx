"""D-T2 researcher-first mapping API integration tests."""

import copy
import hashlib
import json

import pytest
from openpyxl import Workbook, load_workbook

import dt2_mapping_record

from test_security import backend, _login_admin


COLUMNS = ["date", "place", "alias", "participant", "amount"]


@pytest.fixture
def workflow(backend, monkeypatch):
    module, models, root = backend

    client, headers, researcher_id = _login_admin(module)

    workspace = root / "workspace"
    workspace.mkdir()

    records = root / "dt2_runs"

    monkeypatch.setitem(
        module.app.config, "DT2_WORKSPACE", str(workspace)
    )

    monkeypatch.setattr(
        dt2_mapping_record, "RUNS_DIR", records
    )

    monkeypatch.setenv("DT2_MANDATORY_MODE", "strict")
    monkeypatch.setenv("DT2_REQUIRE_INTERVIEWEE", "0")

    path = workspace / "data.xlsx"

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(COLUMNS)
    sheet.append(["2024", "MockTown", "MockAlias", "P001", 500])
    workbook.save(path)

    calls = []

    class MockMapper:
        def is_available(self):
            return True

        def suggest_mapping(self, columns, schema, model=None):
            calls.append({
                "columns": columns,
                "schema": schema,
            })
            return {
                "mapping": {"amount": "Ransom.amount"},
                "transformations": {"amount": "fill_missing"},
            }

    monkeypatch.setattr(module, "SmartMapper", MockMapper)

    payload = {
        "columns": COLUMNS,
        "mandatory_decisions": {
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
        },
        "researcher_approved": True,
        "date_kind": "event",
        "interview_date_approved": False,
    }

    return {
        "module": module,
        "client": client,
        "headers": headers,
        "researcher_id": researcher_id,
        "workspace": workspace,
        "records": records,
        "path": path,
        "payload": payload,
        "calls": calls,
    }


def post(w, endpoint, payload):
    return w["client"].post(
        endpoint, json=payload, headers=w["headers"]
    )


def approved_payload(w):
    response = post(
        w, "/api/suggest-mapping", w["payload"]
    )

    assert response.status_code == 200, response.get_json()

    result = response.get_json()

    return {
        **copy.deepcopy(w["payload"]),
        "mapping": result["mapping"],
        "approval_token": result["approval_token"],
    }


def test_schema_is_neutral(workflow):
    w = workflow

    response = w["client"].get(
        "/api/schema", headers=w["headers"]
    )

    assert response.status_code == 200

    schema = response.get_json()["schema"]

    fields = {
        f["name"]
        for f in schema["Interviewee"]["fields"]
    }

    assert fields == {"id"}
    assert "Victim" not in schema


def test_ai_receives_only_remaining_columns(workflow):
    w = workflow

    before = w["path"].read_bytes()
    payload = approved_payload(w)

    assert w["calls"][0]["columns"] == ["amount"]

    from dt2_mandatory_mapping import RESERVED_TARGETS

    targets = {
        f"{entity}.{field['name']}"
        for entity, definition in
        w["calls"][0]["schema"].items()
        for field in definition["fields"]
    }

    assert not targets.intersection(RESERVED_TARGETS)

    assert payload["mapping"]["date"] == "TraffickingEvent.date"
    assert payload["mapping"]["amount"] == "Ransom.amount"

    assert w["path"].read_bytes() == before


def test_excel_apply_and_audit_record(workflow):
    w = workflow

    original_hash = hashlib.sha256(
        w["path"].read_bytes()
    ).hexdigest()

    payload = approved_payload(w)

    response = post(w, "/api/apply-mapping", payload)

    assert response.status_code == 200, response.get_json()

    record_id = response.get_json()["decision_record_id"]

    workbook = load_workbook(w["path"])
    rows = list(workbook.active.values)

    assert rows[0] == (
        "TraffickingEvent.date",
        "Location.name",
        "Agent.alias",
        "Interviewee.id",
        "Ransom.amount",
    )

    assert rows[1] == (
        "2024", "MockTown", "MockAlias", "P001", 500
    )

    record = json.loads(
        (w["records"] / f"{record_id}.json").read_text()
    )

    context = record["approval_context"]

    assert record["researcher_approved"] is True
    assert context["researcher_id"] == str(w["researcher_id"])
    assert context["source_sha256"] == original_hash

    assert context["mapped_sha256"] == hashlib.sha256(
        w["path"].read_bytes()
    ).hexdigest()


def test_missing_researcher_approval(workflow):
    w = workflow
    w["payload"]["researcher_approved"] = False

    response = post(
        w, "/api/suggest-mapping", w["payload"]
    )

    assert response.status_code == 400
    assert not w["calls"]


@pytest.mark.parametrize("concept", [
    "incident_date", "incident_location", "trafficker"
])
def test_strict_missing_concept(workflow, concept):
    w = workflow

    w["payload"]["mandatory_decisions"][concept] = None

    response = post(
        w, "/api/suggest-mapping", w["payload"]
    )

    assert response.status_code == 400
    assert not w["calls"]


def test_interviewee_policy_is_server_controlled(
    workflow, monkeypatch
):
    w = workflow

    w["payload"]["mandatory_decisions"]["interviewee_number"] = None

    response = post(
        w, "/api/suggest-mapping", w["payload"]
    )

    assert response.status_code == 200
    assert "interviewee_number" in response.get_json()["missing_concepts"]

    monkeypatch.setenv("DT2_REQUIRE_INTERVIEWEE", "1")

    response = post(
        w, "/api/suggest-mapping", w["payload"]
    )

    assert response.status_code == 400


def test_interview_date_requires_explicit_approval(workflow):
    w = workflow
    w["payload"]["date_kind"] = "interview"

    response = post(
        w, "/api/suggest-mapping", w["payload"]
    )

    assert response.status_code == 400

    w["payload"]["interview_date_approved"] = True

    response = post(
        w, "/api/suggest-mapping", w["payload"]
    )

    assert response.status_code == 200
    assert response.get_json()["date_kind"] == "interview"


def test_apply_without_token_is_rejected(workflow):
    w = workflow
    payload = approved_payload(w)

    del payload["approval_token"]

    before = w["path"].read_bytes()

    response = post(w, "/api/apply-mapping", payload)

    assert response.status_code == 400
    assert w["path"].read_bytes() == before


def test_tampered_token_is_rejected(workflow):
    w = workflow
    payload = approved_payload(w)

    payload["approval_token"] = "tampered" + payload["approval_token"]

    response = post(w, "/api/apply-mapping", payload)

    assert response.status_code == 400


def test_fixed_mapping_cannot_be_changed(workflow):
    w = workflow
    payload = approved_payload(w)

    payload["mapping"]["alias"] = "Agent.name"

    before = w["path"].read_bytes()

    response = post(w, "/api/apply-mapping", payload)

    assert response.status_code == 400
    assert w["path"].read_bytes() == before


def test_changed_mandatory_decision_invalidates_token(workflow):
    w = workflow
    payload = approved_payload(w)

    payload["mandatory_decisions"]["trafficker"]["target"] = "Agent.name"
    payload["mapping"]["alias"] = "Agent.name"

    response = post(w, "/api/apply-mapping", payload)

    assert response.status_code == 400


def test_changed_dataset_invalidates_token(workflow):
    w = workflow
    payload = approved_payload(w)

    workbook = load_workbook(w["path"])
    workbook.active["E2"] = 999
    workbook.save(w["path"])

    response = post(w, "/api/apply-mapping", payload)

    assert response.status_code == 400

    workbook = load_workbook(w["path"])
    assert workbook.active["E2"].value == 999


def test_other_researcher_cannot_reuse_token(workflow):
    w = workflow
    payload = approved_payload(w)

    manager = w["module"].user_manager

    manager.create_user("bob", "another-test-password")

    users = manager._load_users()

    for user in users:
        if user["username"] == "bob":
            user["is_admin"] = True

    manager._save_users(users)

    login = w["client"].post("/api/login", json={
        "username": "bob",
        "password": "another-test-password",
    })

    assert login.status_code == 200

    headers = {
        "Authorization": "Bearer " + login.get_json()["access_token"]
    }

    response = w["client"].post(
        "/api/apply-mapping",
        json=payload,
        headers=headers,
    )

    assert response.status_code == 400


def test_unauthenticated_request_rejected(workflow):
    w = workflow

    response = w["client"].post(
        "/api/suggest-mapping",
        json=w["payload"],
    )

    assert response.status_code == 401


def test_json_mapping_preserves_values(workflow):
    w = workflow

    w["path"].unlink()

    uploads = w["workspace"] / "uploads"
    uploads.mkdir()

    path = uploads / "mock.json"

    path.write_text(json.dumps([{
        "date": "2024",
        "place": "MockTown",
        "alias": "MockAlias",
        "participant": "P001",
        "amount": 500,
    }]))

    payload = approved_payload(w)

    response = post(w, "/api/apply-mapping", payload)

    assert response.status_code == 200, response.get_json()

    records = json.loads(path.read_text())

    assert records == [{
        "TraffickingEvent.date": "2024",
        "Location.name": "MockTown",
        "Agent.alias": "MockAlias",
        "Interviewee.id": "P001",
        "Ransom.amount": 500,
    }]


def test_multiple_datasets_rejected(workflow):
    w = workflow

    uploads = w["workspace"] / "uploads"
    uploads.mkdir()

    (uploads / "other.json").write_text("[]")

    response = post(
        w, "/api/suggest-mapping", w["payload"]
    )

    assert response.status_code == 400


def test_record_failure_rolls_back_dataset(
    workflow, monkeypatch
):
    w = workflow
    payload = approved_payload(w)

    before = w["path"].read_bytes()

    def fail_record(*args, **kwargs):
        raise OSError("Synthetic storage failure")

    monkeypatch.setattr(
        dt2_mapping_record,
        "save_mapping_decision",
        fail_record,
    )

    response = post(w, "/api/apply-mapping", payload)

    assert response.status_code == 500
    assert w["path"].read_bytes() == before


def applied_record_id(w):
    payload = approved_payload(w)
    response = post(w, "/api/apply-mapping", payload)
    assert response.status_code == 200, response.get_json()
    return response.get_json()["decision_record_id"]


def test_pipeline_consumes_approved_mapping(workflow):
    from dt2_pipeline_input import load_approved_pipeline_input

    w = workflow
    record_id = applied_record_id(w)

    result = load_approved_pipeline_input(
        w["workspace"], record_id, w["researcher_id"]
    )

    assert result["date_kind"] == "event"
    assert result["rows"] == [{
        "TraffickingEvent.date": "2024",
        "Location.name": "MockTown",
        "Agent.alias": "MockAlias",
        "Interviewee.id": "P001",
        "Ransom.amount": 500,
    }]


def test_pipeline_rejects_modified_dataset(workflow):
    from dt2_pipeline_input import load_approved_pipeline_input

    w = workflow
    record_id = applied_record_id(w)

    workbook = load_workbook(w["path"])
    workbook.active["E2"] = 999
    workbook.save(w["path"])

    with pytest.raises(ValueError, match="Mapped dataset changed"):
        load_approved_pipeline_input(
            w["workspace"], record_id, w["researcher_id"]
        )


def test_pipeline_rejects_other_researcher(workflow):
    from dt2_pipeline_input import load_approved_pipeline_input

    w = workflow
    record_id = applied_record_id(w)

    with pytest.raises(ValueError, match="another researcher"):
        load_approved_pipeline_input(
            w["workspace"], record_id, "other-researcher"
        )


def test_pipeline_requires_valid_record_id(workflow):
    from dt2_pipeline_input import load_approved_pipeline_input

    w = workflow

    with pytest.raises(ValueError, match="Invalid mapping"):
        load_approved_pipeline_input(
            w["workspace"], "../invalid", w["researcher_id"]
        )


# Ali begin: Empty rows test: formatted rows below the table are no records, a blank row inside is kept
def test_empty_rows_at_the_end_are_left_out(workflow):
    from dt2_pipeline_input import load_approved_pipeline_input

    w = workflow
    book = load_workbook(w["path"])
    sheet = book.active
    sheet.append([None] * len(COLUMNS))
    sheet.append(["2025", "MockTown", "MockAlias", "P002", 700])
    for _ in range(30):
        sheet.append([" "] + [""] * (len(COLUMNS) - 1))
    book.save(w["path"])

    result = load_approved_pipeline_input(w["workspace"], applied_record_id(w), w["researcher_id"])
    assert len(result["rows"]) == 3
# Ali end: Empty rows test
