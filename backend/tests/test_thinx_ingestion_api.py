"""End-to-end semantic ingestion API tests without network access."""

import os
import hashlib
import json

import pytest

from cryptography.fernet import Fernet
from rdflib import Graph, Dataset, URIRef
from rdflib.namespace import RDF

from test_dt2_mapping_api import (
    workflow,
    backend,
    applied_record_id,
    post,
)

from thinx_semantic_profile import (
    THINX, PROV, DPV, DCAT,
)

import data_protection
import thinx_ingestion_service


VERSION = "https://example.test/dataset/version/1"


@pytest.fixture
def ingestion(workflow, monkeypatch, request):
    w = workflow
    module = w["module"]

    monkeypatch.setenv(
        "DATA_ENCRYPTION_KEY",
        Fernet.generate_key().decode(),
    )

    monkeypatch.setenv(
        "ID_HMAC_KEY",
        "synthetic-ingestion-test-key-123456789",
    )

    monkeypatch.setattr(
        data_protection, "_fernet", None
    )

    original_hash = hashlib.sha256(
        w["path"].read_bytes()
    ).hexdigest()

    record_id = applied_record_id(w)

    from models import Connection

    live = (
        request.node.name == "test_live_allegrograph_ingestion"
        and os.getenv("THINX_LIVE_TEST") == "1"
    )

    connection = Connection(
        name="Synthetic test",
        host="localhost",
        port=10035,
        repository=(
            os.environ["THINX_LIVE_REPOSITORY"]
            if live else "thinx_doruk_synthetic_test"
        ),
        username=(
            os.environ["THINX_LIVE_USER"]
            if live else "test-user"
        ),
        password=(
            os.environ["THINX_LIVE_PASSWORD"]
            if live else "test-password"
        ),
        user_id=w["researcher_id"],
    )

    module.connection_manager.add_connection(connection)

    folder = w["workspace"].parent / "metadata"
    folder.mkdir()

    manifest_path = folder / "manifest.json"

    manifest = {
        "synthetic_only": True,
        "source_sha256": original_hash,
        "connection_id": connection.id,
        "dataset_scope": "synthetic-dataset-001",
        "version_uri": VERSION,
        "base_uri": "https://example.test/resource/",
    }

    manifest_path.write_text(json.dumps(manifest))

    version = URIRef(VERSION)

    owner = URIRef("https://example.test/owner/1")
    consent = URIRef("https://example.test/consent/1")
    purpose = URIRef("https://example.test/purpose/1")

    metadata = Graph()

    metadata.add((version, RDF.type, DCAT.Dataset))
    metadata.add((version, RDF.type, THINX.DatasetVersion))
    metadata.add((version, THINX.dataOwner, owner))
    metadata.add((owner, RDF.type, PROV.Agent))
    metadata.add((version, THINX.underConsent, consent))
    metadata.add((consent, RDF.type, DPV.Consent))
    metadata.add((version, DPV.hasPurpose, purpose))
    metadata.add((purpose, RDF.type, DPV.Purpose))

    metadata_path = folder / "metadata.ttl"

    metadata.serialize(
        destination=metadata_path, format="turtle"
    )

    monkeypatch.setitem(
        module.app.config,
        "THINX_INGESTION_MANIFEST",
        str(manifest_path),
    )

    calls = []

    def upload(payload, connection, *, version_uri):
        calls.append(payload)

        return {
            "success": True,
            "verified": True,
        }

    monkeypatch.setattr(
        thinx_ingestion_service, "upload_nquads", upload
    )

    w.update({
        "ingestion_payload": {
            "connection_id": connection.id,
            "decision_record_id": record_id,
        },
        "upload_calls": calls,
        "manifest_path": manifest_path,
        "manifest": manifest,
        "metadata_path": metadata_path,
    })

    return w


def ingest(w):
    return post(
        w,
        "/api/push-to-allegrograph",
        w["ingestion_payload"],
    )


def test_approved_dataset_reaches_validated_upload(ingestion):
    w = ingestion

    response = ingest(w)

    assert response.status_code == 200, response.get_json()

    result = response.get_json()["result"]

    assert result["processed_rows"] == 1
    assert result["upload_result"]["verified"] is True

    assert len(w["upload_calls"]) == 1

    payload = w["upload_calls"][0]

    dataset = Dataset()
    dataset.parse(data=payload, format="nquads")

    assert len(dataset) > 0
    assert b"MockAlias" not in payload
    assert b"MockTown" in payload

    assert result["payload_sha256"] == hashlib.sha256(
        payload
    ).hexdigest()


def test_legacy_request_without_record_is_rejected(ingestion):
    w = ingestion

    del w["ingestion_payload"]["decision_record_id"]

    response = ingest(w)

    assert response.status_code == 400
    assert not w["upload_calls"]


def test_manifest_is_required(ingestion, monkeypatch):
    w = ingestion

    monkeypatch.delitem(
        w["module"].app.config,
        "THINX_INGESTION_MANIFEST",
    )

    monkeypatch.delenv(
        "THINX_INGESTION_MANIFEST", raising=False
    )

    response = ingest(w)

    assert response.status_code == 503
    assert not w["upload_calls"]


def test_wrong_dataset_manifest_blocks_upload(ingestion):
    w = ingestion

    w["manifest"]["source_sha256"] = "0" * 64

    w["manifest_path"].write_text(
        json.dumps(w["manifest"])
    )

    response = ingest(w)

    assert response.status_code == 400
    assert not w["upload_calls"]


def test_missing_consent_blocks_api_upload(ingestion):
    w = ingestion

    graph = Graph().parse(
        w["metadata_path"], format="turtle"
    )

    graph.remove((
        URIRef(VERSION),
        THINX.underConsent,
        None,
    ))

    graph.serialize(
        destination=w["metadata_path"],
        format="turtle",
    )

    response = ingest(w)

    assert response.status_code == 422
    assert not w["upload_calls"]


def test_transport_failure_is_not_api_success(
    ingestion, monkeypatch
):
    from thinx_allegrograph_transport import (
        AllegroGraphUploadError,
    )

    w = ingestion

    def fail(*args, **kwargs):
        raise AllegroGraphUploadError(
            "Synthetic network failure."
        )

    monkeypatch.setattr(
        thinx_ingestion_service, "upload_nquads", fail
    )

    response = ingest(w)

    assert response.status_code == 502
    assert response.get_json()["success"] is False


def test_unauthenticated_ingestion_rejected(ingestion):
    w = ingestion

    response = w["client"].post(
        "/api/push-to-allegrograph",
        json=w["ingestion_payload"],
    )

    assert response.status_code == 401
    assert not w["upload_calls"]


@pytest.mark.skipif(
    os.getenv("THINX_LIVE_TEST") != "1",
    reason="Explicit opt-in required for live AllegroGraph test.",
)
def test_live_allegrograph_ingestion(
    ingestion, monkeypatch
):
    """Live synthetic integration; never run by default."""

    import re
    import requests

    from thinx_allegrograph_transport import upload_nquads

    w = ingestion

    repository = os.environ["THINX_LIVE_REPOSITORY"]

    assert re.fullmatch(
        r"thinx_doruk_e2e_[0-9a-f]{12}",
        repository,
    )

    url = (
        "http://allegrograph:10035/repositories/"
        + repository
    )

    auth = (
        os.environ["THINX_LIVE_USER"],
        os.environ["THINX_LIVE_PASSWORD"],
    )

    def request(method, path="", **kwargs):
        return requests.request(
            method,
            url + path,
            auth=auth,
            timeout=(10, 120),
            allow_redirects=False,
            **kwargs,
        )

    # Never overwrite an existing repository.
    response = request(
        "PUT",
        params={"override": "false"},
    )

    assert response.status_code in (200, 201, 204), (
        f"Repository creation HTTP {response.status_code}"
    )

    response = request("GET", "/size")

    assert response.status_code == 200
    assert int(response.text.strip()) == 0

    # Restore the actual network transport.
    monkeypatch.setattr(
        thinx_ingestion_service,
        "upload_nquads",
        upload_nquads,
    )

    response = ingest(w)

    assert response.status_code == 200, response.get_json()

    result = response.get_json()["result"]

    assert result["processed_rows"] == 1

    uploaded = result["upload_result"]

    assert uploaded["verified"] is True
    assert uploaded["version_graph_triples"] > 0
    assert uploaded["restricted_graph_triples"] > 0

    response = request("GET", "/size")

    assert response.status_code == 200

    total = int(response.text.strip())

    assert total == uploaded["total_uploaded_quads"]

    # Verify that actual queryable incident data exists.
    query = """
    PREFIX hds: <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#>
    PREFIX schema: <http://schema.org/>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

    SELECT ?incident ?actor ?label
    WHERE {
        GRAPH <https://example.test/dataset/version/1> {
            ?incident a hds:Incident ;
                hds:involves ?actor ;
                schema:location ?place .
            ?place rdfs:label ?label .
        }
    }
    """

    response = request(
        "GET",
        params={"query": query},
        headers={
            "Accept": "application/sparql-results+json"
        },
    )

    assert response.status_code == 200

    rows = response.json()["results"]["bindings"]

    assert len(rows) == 1
    assert rows[0]["label"]["value"] == "MockTown"

    assert "MockAlias" not in rows[0]["actor"]["value"]
    assert "/actor/actor-" in rows[0]["actor"]["value"]

    # Re-uploading the same version must be blocked.
    duplicate = ingest(w)

    assert duplicate.status_code == 409

    response = request("GET", "/size")

    assert response.status_code == 200
    assert int(response.text.strip()) == total

    # Dataset B: independent source, approval and version.
    from openpyxl import load_workbook
    import dt2_mapping_record

    first_record_id = w["ingestion_payload"]["decision_record_id"]

    first_record = json.loads(
        (
            dt2_mapping_record.RUNS_DIR
            / f"{first_record_id}.json"
        ).read_text(encoding="utf-8")
    )

    reverse_mapping = {
        target: source
        for source, target in first_record["mapping"].items()
    }

    workbook = load_workbook(w["path"])
    sheet = workbook.active

    # Restore original source column names and create
    # a different synthetic dataset.
    for cell in sheet[1]:
        target = cell.value

        if target == "TraffickingEvent.date":
            sheet.cell(2, cell.column).value = "2025"

        elif target == "Agent.alias":
            sheet.cell(2, cell.column).value = " mockalias "

        elif target == "Ransom.amount":
            sheet.cell(2, cell.column).value = 750

        if target in reverse_mapping:
            cell.value = reverse_mapping[target]

    workbook.save(w["path"])
    workbook.close()

    second_hash = hashlib.sha256(
        w["path"].read_bytes()
    ).hexdigest()

    assert second_hash != result["source_sha256"]

    second_record_id = applied_record_id(w)

    assert second_record_id != first_record_id

    second_version = (
        "https://example.test/dataset-B/version/1"
    )

    metadata_a = Graph().parse(
        w["metadata_path"], format="turtle"
    )

    metadata_b = Graph()

    for s, p, o in metadata_a:
        metadata_b.add((
            URIRef(second_version) if s == URIRef(VERSION) else s,
            p,
            URIRef(second_version) if o == URIRef(VERSION) else o,
        ))

    metadata_b.serialize(
        destination=w["metadata_path"],
        format="turtle",
    )

    w["manifest"].update({
        "source_sha256": second_hash,
        "dataset_scope": "synthetic-dataset-002",
        "version_uri": second_version,
    })

    w["manifest_path"].write_text(
        json.dumps(w["manifest"])
    )

    w["ingestion_payload"]["decision_record_id"] = (
        second_record_id
    )

    response_b = ingest(w)

    assert response_b.status_code == 200, response_b.get_json()

    result_b = response_b.get_json()["result"]

    assert result_b["upload_result"]["verified"] is True

    # Verify both independent named graphs through SPARQL.
    cross_query = """
    PREFIX hds: <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#>
    PREFIX schema: <http://schema.org/>
    PREFIX thinx: <https://thinx.example/ns#>

    SELECT ?version ?incident ?actor ?place ?participant
    WHERE {
        VALUES ?version {
            <https://example.test/dataset/version/1>
            <https://example.test/dataset-B/version/1>
        }

        GRAPH ?version {
            ?incident a hds:Incident ;
                hds:involves ?actor ;
                schema:location ?place ;
                thinx:interviewee ?participant .
        }
    }
    """

    cross_response = request(
        "GET",
        params={"query": cross_query},
        headers={
            "Accept": "application/sparql-results+json"
        },
    )

    assert cross_response.status_code == 200

    cross_rows = cross_response.json()[
        "results"
    ]["bindings"]

    assert len(cross_rows) == 2

    distinct = {
        field: len({
            row[field]["value"]
            for row in cross_rows
        })
        for field in (
            "version",
            "incident",
            "actor",
            "place",
            "participant",
        )
    }

    assert distinct == {
        "version": 2,
        "incident": 2,
        "actor": 1,
        "place": 1,
        "participant": 2,
    }

    final_size_response = request("GET", "/size")

    assert final_size_response.status_code == 200

    final_size = int(final_size_response.text.strip())

    assert final_size == (
        total
        + result_b["upload_result"]["total_uploaded_quads"]
    )

    print("\n===== CROSS-DATASET EVIDENCE =====")

    print(json.dumps({
        "repository": repository,
        "dataset_a_version": VERSION,
        "dataset_b_version": second_version,
        "distinct_counts": distinct,
        "shared_actor_uri": cross_rows[0]["actor"]["value"],
        "shared_location_uri": cross_rows[0]["place"]["value"],
        "total_quads_after_both_uploads": final_size,
        "sparql_results": cross_rows,
    }, indent=2))

    print("\n===== LIVE ALLEGROGRAPH EVIDENCE =====")

    print(json.dumps({
        "repository": repository,
        "cdm_version": result["cdm_version"],
        "cdm_commit": result["cdm_commit"],
        "processed_rows": result["processed_rows"],
        "payload_sha256": result["payload_sha256"],
        "version_graph_triples": (
            uploaded["version_graph_triples"]
        ),
        "restricted_graph_triples": (
            uploaded["restricted_graph_triples"]
        ),
        "repository_total_quads": total,
        "sparql_result_count": len(rows),
        "location": rows[0]["label"]["value"],
        "actor_uri": rows[0]["actor"]["value"],
        "duplicate_upload_status": duplicate.status_code,
    }, indent=2))
