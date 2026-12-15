"""Manifests follow the connections and are filled in through the API only."""

import json

import pytest
from rdflib import Graph

import thinx_ingestion_metadata
from test_connection_authorization import setup_accounts
from test_dt2_mapping_api import workflow, backend, applied_record_id, post
from test_thinx_ingestion_api import ingestion, ingest

FORM = {
    "name": "Team repository", "host": "allegrograph", "port": 10035,
    "repository": "thinx_team_demo", "username": "u", "password": "p",
}
DETAILS = {
    "dataset_name": "Interviews 2026", "synthetic": True,
    "owner": "Research group", "consent": "Consent form A", "purpose": "Research",
    "value_review_required": False,
}


# Connection made through the API, with the folder where its manifest belongs
@pytest.fixture
def made(ingestion):
    w = ingestion
    response = post(w, "/api/connections", FORM)
    assert response.status_code == 201, response.get_json()
    w["id"] = response.get_json()["connection"]["id"]
    w["folder"] = w["manifest_path"].parent / "connections" / w["id"]
    w["ingestion_payload"]["connection_id"] = w["id"]
    return w


def manifest(w):
    return json.loads((w["folder"] / "manifest.json").read_text(encoding="utf-8"))


def put(w, path, data):
    return w["client"].put(path, json=data, headers=w["headers"])


def confirm(w, **changes):
    return put(w, f"/api/connections/{w['id']}/ingestion-details", {
        "details": {**DETAILS, **changes},
        "decision_record_id": w["ingestion_payload"]["decision_record_id"],
    })


def test_create_writes_a_draft_that_blocks_the_push(made):
    assert manifest(made)["status"] == "draft"
    response = ingest(made)
    assert response.status_code == 400
    assert "not confirmed" in response.get_json()["error"]
    assert not made["upload_calls"]


def test_confirmed_details_reach_the_upload(made):
    response = confirm(made)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["version_number"] == 1
    assert manifest(made)["source_sha256"] == made["manifest"]["source_sha256"]

    response = ingest(made)
    assert response.status_code == 200, response.get_json()
    assert b"Research group" in made["upload_calls"][0]
    assert manifest(made)["versions"]["interviews-2026"]["uploaded"] is True


def test_version_number_moves_only_after_an_upload(made):
    import ingestion_manifests
    assert confirm(made).get_json()["version_number"] == 1
    assert confirm(made).get_json()["version_number"] == 1
    ingestion_manifests.mark_uploaded(
        made["manifest_path"], made["id"], manifest(made)["version_uri"])
    assert confirm(made).get_json()["version_number"] == 2


def test_new_target_needs_a_new_confirmation(made):
    assert confirm(made).status_code == 200
    response = put(made, f"/api/connections/{made['id']}", {**FORM, "repository": "thinx_team_other"})
    assert response.status_code == 200
    assert manifest(made)["status"] == "draft"
    assert manifest(made)["details"]["owner"] == "Research group"
    assert ingest(made).status_code == 400


def test_target_is_checked_even_without_the_draft_step(made):
    assert confirm(made).status_code == 200
    made["module"].connection_manager.update_connection(made["id"], {"repository": "thinx_team_other"})
    response = ingest(made)
    assert response.status_code == 400
    assert "another server or repository" in response.get_json()["error"]


def test_rename_keeps_the_confirmation(made):
    assert confirm(made).status_code == 200
    assert put(made, f"/api/connections/{made['id']}", {**FORM, "name": "New name"}).status_code == 200
    assert manifest(made)["status"] == "confirmed"


def test_delete_archives_the_manifest(made):
    assert confirm(made).status_code == 200
    response = made["client"].delete(f"/api/connections/{made['id']}", headers=made["headers"])
    assert response.status_code == 200
    assert not made["folder"].exists()
    kept = list((made["folder"].parent / "_archive").glob(f"{made['id']}_*/metadata.ttl"))
    assert len(kept) == 1


@pytest.mark.parametrize("field", ["dataset_name", "owner"])
def test_real_data_needs_name_and_owner(made, field):
    response = confirm(made, synthetic=False, **{field: " "})
    assert response.status_code == 400
    assert "is required" in response.get_json()["error"]
    assert manifest(made)["status"] == "draft"


def test_real_data_goes_up_without_consent_and_purpose(made, monkeypatch):
    from thinx_semantic_profile import DPV, THINX
    monkeypatch.setattr(thinx_ingestion_metadata.config, "ALLOW_REAL_DATA_INGESTION", True)
    response = confirm(made, synthetic=False, consent=" ", purpose="")
    assert response.status_code == 200, response.get_json()
    graph = Graph().parse(made["folder"] / "metadata.ttl")
    assert not list(graph.objects(None, THINX.underConsent))
    assert not list(graph.objects(None, DPV.hasPurpose))

    response = ingest(made)
    assert response.status_code == 200, response.get_json()
    codes = {i["code"] for i in response.get_json()["result"]["validation_report"]["issues"]}
    assert {"CONSENT_INVALID", "PURPOSE_REVIEW"} <= codes


def test_kind_of_data_must_be_chosen(made):
    assert confirm(made, synthetic=None).status_code == 400


def test_real_data_stays_blocked_when_switched_off(made, monkeypatch):
    monkeypatch.setattr(thinx_ingestion_metadata.config, "ALLOW_REAL_DATA_INGESTION", False)
    response = confirm(made, synthetic=False)
    assert response.status_code == 400
    assert "Real-data ingestion is disabled" in response.get_json()["error"]
    assert ingest(made).status_code == 400


def test_real_data_refuses_example_addresses(made, monkeypatch):
    monkeypatch.setattr(thinx_ingestion_metadata.config, "ALLOW_REAL_DATA_INGESTION", True)
    response = confirm(made, synthetic=False, owner="https://example.test/owner/1")
    assert response.status_code == 400
    assert "example addresses" in response.get_json()["error"]


def test_entered_web_address_and_other_scripts_are_kept(made):
    assert confirm(made, dataset_name="مصاحبه", owner="https://orcid.org/0000").status_code == 200
    graph = Graph().parse(made["folder"] / "metadata.ttl")
    assert "https://orcid.org/0000" in {str(s) for s in graph.subjects()}
    assert manifest(made)["dataset_scope"]


def test_details_entered_with_the_connection(ingestion):
    response = post(ingestion, "/api/connections", {**FORM, "ingestion_details": DETAILS})
    connection_id = response.get_json()["connection"]["id"]
    stored = ingestion["client"].get(
        f"/api/connections/{connection_id}/ingestion-details", headers=ingestion["headers"]).get_json()
    assert stored["details"]["owner"] == "Research group"
    assert stored["confirmed"] is False


def test_researcher_cannot_enter_or_confirm_details(backend):
    _, client, _, headers, _, _ = setup_accounts(backend)
    assert client.post("/api/connections", headers=headers,
                       json={**FORM, "ingestion_details": DETAILS}).status_code == 403
    made = client.post("/api/connections", headers=headers, json=FORM)
    assert made.status_code == 201
    url = f"/api/connections/{made.get_json()['connection']['id']}/ingestion-details"
    assert client.get(url, headers=headers).status_code == 403
    assert client.put(url, headers=headers, json={"details": DETAILS}).status_code == 403


# ---------------------------------------------------------------- approval of the target

REMOTE = {**FORM, "host": "https://agraph.example.org", "port": 443, "repository": "Own_Repository"}


@pytest.fixture
def remote(made):
    assert put(made, f"/api/connections/{made['id']}", REMOTE).status_code == 200
    return made


def approve(w, **changes):
    return put(w, f"/api/connections/{w['id']}/ingestion-details", {
        "details": {**DETAILS, **changes}, "approve_target": True,
        "decision_record_id": w["ingestion_payload"]["decision_record_id"],
    })


def approved(w):
    return w["client"].get(f"/api/connections/{w['id']}/ingestion-details",
                           headers=w["headers"]).get_json()["target_approved"]


def test_unlisted_target_needs_approval(remote):
    assert approved(remote) is False
    response = confirm(remote)
    assert response.status_code == 400
    assert "Approve this server" in response.get_json()["error"]

    response = approve(remote)
    assert response.status_code == 200, response.get_json()
    assert approved(remote) is True
    assert confirm(remote).status_code == 200
    assert ingest(remote).status_code == 200


def test_approval_ends_with_the_target(remote):
    assert approve(remote).status_code == 200
    put(remote, f"/api/connections/{remote['id']}", {**REMOTE, "repository": "Other"})
    assert approved(remote) is False
    assert confirm(remote).status_code == 400
    put(remote, f"/api/connections/{remote['id']}", REMOTE)
    assert approved(remote) is False


def test_approval_does_not_switch_real_data_on(remote, monkeypatch):
    monkeypatch.setattr(thinx_ingestion_metadata.config, "ALLOW_REAL_DATA_INGESTION", False)
    assert approve(remote, synthetic=False).status_code == 400
    assert ingest(remote).status_code == 400
