"""End-to-end semantic ingestion API tests without network access."""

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
def ingestion(workflow, monkeypatch):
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

    connection = Connection(
        name="Synthetic test",
        host="localhost",
        port=10035,
        repository="thinx_doruk_synthetic_test",
        username="test-user",
        password="test-password",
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
