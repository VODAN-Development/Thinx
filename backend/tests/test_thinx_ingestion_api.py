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


VERSION = "https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/synthetic/dataset/version/1"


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
        # Ali begin: Team repository prefix: the offline test repository follows the thinx_team_ rule
        repository=(
            os.environ["THINX_LIVE_REPOSITORY"]
            if live else "thinx_team_synthetic_test"
        ),
        # Ali end: Team repository prefix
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
        "base_uri": "https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/synthetic/resource/",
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
    metadata.add((consent, THINX.dataOwner, owner))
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


# Ali begin: Optional consent: the API uploads without consent and reports a warning
def test_missing_consent_warns_on_api_upload(ingestion):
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

    assert response.status_code == 200, response.get_json()
    assert len(w["upload_calls"]) == 1
    report = response.get_json()["result"]["validation_report"]
    assert report["status"] == "passed_with_warnings"
    assert any(issue["code"] == "CONSENT_INVALID" for issue in report["issues"])
# Ali end: Optional consent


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


# Ali begin: Cleanup after push tests: the uploaded spreadsheet goes after a verified push and stays after a failed one
def test_verified_push_removes_uploaded_source(ingestion):
    w = ingestion

    response = ingest(w)

    assert response.status_code == 200, response.get_json()
    assert "data.xlsx" in response.get_json()["result"]["removed_files"]
    assert not w["path"].exists()


def test_retry_after_verified_cleanup_returns_client_error(ingestion):
    w = ingestion

    first = ingest(w)

    assert first.status_code == 200
    assert not w["path"].exists()
    assert len(w["upload_calls"]) == 1

    retry = ingest(w)

    assert retry.status_code == 400
    assert retry.get_json()["success"] is False
    assert len(w["upload_calls"]) == 1
    assert not w["path"].exists()


def test_failed_push_keeps_uploaded_source(ingestion, monkeypatch):
    from thinx_allegrograph_transport import AllegroGraphUploadError

    w = ingestion

    def fail(*args, **kwargs):
        raise AllegroGraphUploadError("Synthetic network failure.")

    monkeypatch.setattr(thinx_ingestion_service, "upload_nquads", fail)

    assert ingest(w).status_code == 502
    assert w["path"].exists()
# Ali end: Cleanup after push tests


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

    # Ali begin: Team repository prefix: live runs must target a thinx_team_e2e_* repository
    assert re.fullmatch(
        r"thinx_team_e2e_[0-9a-f]{12}",
        repository,
    )
    # Ali end: Team repository prefix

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

    # Keep only the synthetic test fixture in memory.
    mapped_source = w["path"].read_bytes()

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
        GRAPH <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/synthetic/dataset/version/1> {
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
    assert rows[0]["actor"]["value"].startswith(w["manifest"]["base_uri"] + "actor/actor-")

    # Verified ingestion removes the workspace spreadsheet.
    assert not w["path"].exists()

    # Retrying without a source must fail safely.
    missing_source = ingest(w)
    assert missing_source.status_code == 400
    assert not w["path"].exists()

    response = request("GET", "/size")
    assert response.status_code == 200
    assert int(response.text.strip()) == total

    # Restore the exact approved synthetic fixture only
    # to exercise the actual duplicate-version upload guard.
    w["path"].write_bytes(mapped_source)

    try:
        duplicate = ingest(w)
        assert duplicate.status_code == 409
    finally:
        w["path"].unlink(missing_ok=True)

    print("PASS: Missing-source retry rejected with HTTP 400")
    print("PASS: Duplicate version rejected with HTTP 409")

    response = request("GET", "/size")

    assert response.status_code == 200
    assert int(response.text.strip()) == total

    # Dataset B: independently labelled source and approval.
    from openpyxl import Workbook
    from dt2_pipeline_input import load_approved_pipeline_input
    import dt2_mapping_record

    first_record_id = w["ingestion_payload"]["decision_record_id"]

    first_record = json.loads(
        (
            dt2_mapping_record.RUNS_DIR
            / f"{first_record_id}.json"
        ).read_text(encoding="utf-8")
    )

    columns_a = list(w["payload"]["columns"])

    columns_b = [
        "incident_year",
        "event_location",
        "trafficker_alias",
        "interview_number",
        "ransom_paid",
    ]

    assert not set(columns_a).intersection(columns_b)

    # Create an independently labelled synthetic workbook.
    workbook = Workbook()
    sheet = workbook.active

    sheet.append(columns_b)
    sheet.append([
        "2025",
        "MockTown",
        " mockalias ",
        "P001",
        750,
    ])

    workbook.save(w["path"])
    workbook.close()

    second_hash = hashlib.sha256(
        w["path"].read_bytes()
    ).hexdigest()

    assert second_hash != result["source_sha256"]

    # Explicit researcher decisions for the new source labels.
    w["payload"]["columns"] = columns_b

    w["payload"]["mandatory_decisions"] = {
        "incident_date": {
            "source": "incident_year",
            "target": "TraffickingEvent.date",
        },
        "incident_location": {
            "source": "event_location",
            "target": "Location.name",
        },
        "trafficker": {
            "source": "trafficker_alias",
            "target": "Agent.alias",
        },
        "interviewee_number": {
            "source": "interview_number",
            "target": "Interviewee.id",
        },
    }

    class DatasetBMockMapper:
        def is_available(self):
            return True

        def suggest_mapping(
            self, columns, schema, model=None
        ):
            assert columns == ["ransom_paid"]

            w["calls"].append({
                "columns": columns,
                "schema": schema,
            })

            return {
                "mapping": {
                    "ransom_paid": "Ransom.amount",
                },
                "transformations": {},
            }

    monkeypatch.setattr(
        w["module"],
        "SmartMapper",
        DatasetBMockMapper,
    )

    second_record_id = applied_record_id(w)

    assert second_record_id != first_record_id

    second_record = json.loads(
        (
            dt2_mapping_record.RUNS_DIR
            / f"{second_record_id}.json"
        ).read_text(encoding="utf-8")
    )

    expected_mapping = {
        "incident_year": "TraffickingEvent.date",
        "event_location": "Location.name",
        "trafficker_alias": "Agent.alias",
        "interview_number": "Interviewee.id",
        "ransom_paid": "Ransom.amount",
    }

    assert second_record["mapping"] == expected_mapping

    assert second_record["researcher_approved"] is True

    assert set(first_record["mapping"].values()) == set(
        second_record["mapping"].values()
    )

    assert second_record["approval_context"][
        "source_sha256"
    ] == second_hash

    approved_b = load_approved_pipeline_input(
        w["workspace"],
        second_record_id,
        w["researcher_id"],
    )

    assert approved_b["rows"] == [{
        "TraffickingEvent.date": "2025",
        "Location.name": "MockTown",
        "Agent.alias": " mockalias ",
        "Interviewee.id": "P001",
        "Ransom.amount": 750,
    }]

    assert w["calls"][-1]["columns"] == ["ransom_paid"]

    print("\n===== D-T2 MAPPING ACCEPTANCE EVIDENCE =====")

    print(json.dumps({
        "dataset_a_columns": columns_a,
        "dataset_b_columns": columns_b,
        "dataset_a_mapping": first_record["mapping"],
        "dataset_b_mapping": second_record["mapping"],
        "same_semantic_targets": True,
        "independent_approval_records": True,
        "approved_values_preserved": True,
        "ai_received_only_remaining_columns": True,
    }, indent=2))

    second_version = (
        "https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/synthetic/dataset-B/version/1"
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

    SELECT ?version ?incident ?actor ?place ?participant ?assertion ?standardised
    WHERE {
        VALUES ?version {
            <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/synthetic/dataset/version/1>
            <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/synthetic/dataset-B/version/1>
        }

        GRAPH ?version {
            ?incident a hds:Incident ;
                hds:involves ?actor ;
                schema:location ?place ;
                hds:hasLocation ?assertion ;
                hds:interviewee ?participant .

            ?assertion a hds:LocationAssertion ;
                hds:locationType hds:incidentLocation ;
                hds:associatedEventOrStage ?incident ;
                hds:standardisedLocation ?standardised .

            FILTER (STR(?place) = STR(?standardised))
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
            "assertion",
            "standardised",
        )
    }

    assert distinct == {
        "version": 2,
        "incident": 2,
        "actor": 1,
        "place": 1,
        "participant": 2,
        "assertion": 2,
        "standardised": 1,
    }

    # Verify the shared HDS actor and temporal model
    # directly in the uploaded named graphs.
    alignment_query = """
    PREFIX hds: <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#>
    PREFIX schema: <http://schema.org/>
    PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>

    SELECT ?version ?actor ?date
    WHERE {
        VALUES ?version {
            <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/synthetic/dataset/version/1>
            <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/synthetic/dataset-B/version/1>
        }

        GRAPH ?version {
            ?incident a hds:Incident ;
                hds:involves ?actor ;
                schema:startDate ?date .

            ?actor a hds:Actor, hds:Person ;
                hds:sensitivity hds:SensitiveDataInstance .

            FILTER (DATATYPE(?date) = xsd:gYear)
        }

        BIND(
            IRI(CONCAT(STR(?version), "/restricted"))
            AS ?restricted
        )

        GRAPH ?restricted {
            ?actor hds:alias ?ciphertext .
            FILTER (STRSTARTS(STR(?ciphertext), "enc:v1:"))
        }

        FILTER NOT EXISTS {
            GRAPH ?version {
                ?actor hds:alias ?exposedAlias .
            }
        }
    }
    """

    alignment_response = request(
        "GET",
        params={"query": alignment_query},
        headers={
            "Accept": "application/sparql-results+json"
        },
    )

    assert alignment_response.status_code == 200

    aligned_rows = alignment_response.json()[
        "results"
    ]["bindings"]

    assert len(aligned_rows) == 2

    assert {
        row["version"]["value"]
        for row in aligned_rows
    } == {VERSION, second_version}

    assert {
        row["date"]["value"]
        for row in aligned_rows
    } == {"2024", "2025"}

    assert len({
        row["actor"]["value"]
        for row in aligned_rows
    }) == 1

    print("\n===== HDS ALIGNMENT LIVE EVIDENCE =====")

    print(json.dumps({
        "shared_actor_model": "PASS",
        "shared_date_property": "PASS",
        "encrypted_alias_restricted": True,
        "distinct_versions": 2,
        "distinct_actors": 1,
        "matching_incidents": len(aligned_rows),
    }, indent=2))

    # Search by a server-side HMAC identifier rather than
    # comparing encrypted aliases or sending plaintext.
    from data_protection import stable_id

    search_evidence = []

    for search_value, expected_count in [
        ("MockAlias", 2),
        (" mockalias ", 2),
        ("DifferentSyntheticAlias", 0),
    ]:
        actor_uri = URIRef(
            w["manifest"]["base_uri"].rstrip("/")
            + "/actor/"
            + stable_id("actor", search_value)
        )

        search_query = cross_query.replace(
            "WHERE {",
            "WHERE {\n        VALUES ?actor { "
            + actor_uri.n3()
            + " }",
            1,
        )

        assert search_value.strip().casefold() not in (
            search_query.casefold()
        )

        search_response = request(
            "GET",
            params={"query": search_query},
            headers={
                "Accept": "application/sparql-results+json"
            },
        )

        assert search_response.status_code == 200

        matches = search_response.json()[
            "results"
        ]["bindings"]

        assert len(matches) == expected_count

        if expected_count:
            assert {
                row["version"]["value"]
                for row in matches
            } == {VERSION, second_version}

            assert {
                row["actor"]["value"]
                for row in matches
            } == {str(actor_uri)}

        search_evidence.append({
            "expected_matches": expected_count,
            "actual_matches": len(matches),
            "plaintext_in_sparql": False,
        })

    print("\n===== HMAC ACTOR SEARCH EVIDENCE =====")

    print(json.dumps({
        "synthetic_only": True,
        "search_method": "server-side HMAC exact match",
        "dataset_scope": "two explicit version graphs",
        "cases": search_evidence,
    }, indent=2))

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


def test_api_returns_safe_consent_feedback(ingestion):
    w = ingestion

    graph = Graph().parse(
        w["metadata_path"], format="turtle"
    )

    # Ali begin: Optional consent: a second consent is the invalid case now
    consent = graph.value(URIRef(VERSION), THINX.underConsent)
    other = URIRef(str(consent) + "-other")
    for p, o in list(graph.predicate_objects(consent)):
        graph.add((other, p, o))
    graph.add((URIRef(VERSION), THINX.underConsent, other))
    # Ali end: Optional consent

    graph.serialize(
        destination=w["metadata_path"],
        format="turtle",
    )

    response = ingest(w)

    assert response.status_code == 422
    assert not w["upload_calls"]

    report = response.get_json()["validation_report"]

    assert report["can_upload"] is False
    assert report["status"] == "blocked"

    assert any(
        issue["code"] == "CONSENT_INVALID"
        for issue in report["issues"]
    )

    assert "technical_error" not in report

    for issue in report["issues"]:
        assert "value" not in issue
        assert "record" not in issue
        assert "property_uri" not in issue


def test_api_returns_safe_purpose_warning(ingestion):
    w = ingestion

    graph = Graph().parse(
        w["metadata_path"], format="turtle"
    )

    graph.remove((
        URIRef(VERSION),
        DPV.hasPurpose,
        None,
    ))

    graph.serialize(
        destination=w["metadata_path"],
        format="turtle",
    )

    response = ingest(w)

    assert response.status_code == 200, response.get_json()
    assert len(w["upload_calls"]) == 1

    report = response.get_json()["result"]["validation_report"]

    assert report["status"] == "passed_with_warnings"
    assert report["can_upload"] is True

    assert any(
        issue["code"] == "PURPOSE_REVIEW"
        for issue in report["issues"]
    )


def test_api_returns_safe_success_report(ingestion):
    w = ingestion

    response = ingest(w)

    assert response.status_code == 200

    report = response.get_json()["result"]["validation_report"]

    assert report["can_upload"] is True
    assert report["counts"]["Violation"] == 0

    assert "technical_error" not in report
    assert "target_coverage" not in report
    assert "required_target_coverage" not in report


def test_mixed_date_column_preserves_datatypes(ingestion):
    from collections import Counter
    from datetime import datetime
    from openpyxl import Workbook
    from rdflib import Literal
    from rdflib.namespace import XSD
    from thinx_semantic_profile import HDS, SCHEMA

    w = ingestion

    # Create one independently approved synthetic workbook
    # containing different date precisions in the same column.
    workbook = Workbook()
    sheet = workbook.active

    sheet.append(w["payload"]["columns"])

    values = [
        "2024",
        "2024-03",
        "2024-03-15",
        datetime(2024, 3, 15, 14, 30, 0),
        "2024-03-15T16:45:00Z",
    ]

    for index, value in enumerate(values, start=1):
        sheet.append([
            value,
            "MockTown",
            "MockAlias",
            f"P{index:03d}",
            500,
        ])

    workbook.save(w["path"])
    workbook.close()

    source_hash = hashlib.sha256(
        w["path"].read_bytes()
    ).hexdigest()

    record_id = applied_record_id(w)

    w["ingestion_payload"]["decision_record_id"] = (
        record_id
    )

    w["manifest"]["source_sha256"] = source_hash

    w["manifest_path"].write_text(
        json.dumps(w["manifest"])
    )

    response = ingest(w)

    assert response.status_code == 200, response.get_json()

    result = response.get_json()["result"]

    assert result["processed_rows"] == 5
    assert result["validation_report"]["can_upload"]
    assert len(w["upload_calls"]) == 1

    dataset = Dataset()

    dataset.parse(
        data=w["upload_calls"][0],
        format="nquads",
    )

    graph = dataset.graph(URIRef(VERSION))

    events = set(graph.subjects(RDF.type, HDS.Incident))

    assert len(events) == 5

    dates = []

    for event in events:
        event_dates = list(
            graph.objects(event, SCHEMA.startDate)
        )

        assert len(event_dates) == 1
        assert graph.value(event, THINX.rawDate) is None
        assert graph.value(event, THINX.eventDate) is None

        dates.extend(event_dates)

    counts = Counter(value.datatype for value in dates)

    assert counts == {
        XSD.gYear: 1,
        XSD.gYearMonth: 1,
        XSD.date: 1,
        XSD.dateTime: 2,
    }

    assert Literal(
        "2024", datatype=XSD.gYear
    ) in dates

    assert Literal(
        "2024-03", datatype=XSD.gYearMonth
    ) in dates

    assert Literal(
        "2024-03-15", datatype=XSD.date
    ) in dates

    assert Literal(
        datetime(2024, 3, 15, 14, 30, 0),
        datatype=XSD.dateTime,
    ) in dates

    assert Literal(
        "2024-03-15T16:45:00Z",
        datatype=XSD.dateTime,
    ) in dates

    print("\n===== MIXED DATE COLUMN EVIDENCE =====")

    print(json.dumps({
        "source_column": "date",
        "processed_rows": len(events),
        "datatype_counts": {
            str(key): value
            for key, value in counts.items()
        },
        "original_precision_preserved": True,
        "researcher_approved": True,
        "validation_passed": True,
    }, indent=2))


def test_required_value_review_cannot_be_bypassed(
    ingestion, monkeypatch
):
    w = ingestion

    directory = w["workspace"].parent / "value_reviews"

    monkeypatch.setitem(
        w["module"].app.config,
        "DT2_VALUE_REVIEW_DIR",
        str(directory),
    )

    w["manifest"]["value_review_required"] = True

    w["manifest_path"].write_text(
        json.dumps(w["manifest"])
    )

    response = ingest(w)

    assert response.status_code == 400
    assert not w["upload_calls"]

    response = post(
        w,
        "/api/value-review/suggest",
        w["ingestion_payload"],
    )

    assert response.status_code == 200, response.get_json()

    review = response.get_json()

    assert review["issues"] == []

    response = post(
        w,
        "/api/value-review/approve",
        {
            **w["ingestion_payload"],
            "review_id": review["review_id"],
            "decisions": [],
        },
    )

    assert response.status_code == 200, response.get_json()

    record_id = response.get_json()[
        "value_decision_record_id"
    ]

    w["ingestion_payload"][
        "value_decision_record_id"
    ] = record_id

    response = ingest(w)

    assert response.status_code == 200, response.get_json()

    result = response.get_json()["result"]

    assert result["value_decision_record_id"] == record_id
    assert result["accepted_value_count"] == 0
    assert len(w["upload_calls"]) == 1

    assert len(list(directory.glob("*.json"))) == 2


def test_value_review_requires_authentication(ingestion):
    w = ingestion

    for endpoint in (
        "/api/value-review/suggest",
        "/api/value-review/approve",
    ):
        response = w["client"].post(
            endpoint,
            json=w["ingestion_payload"],
        )

        assert response.status_code == 401


def test_value_review_disabled_for_legacy_manifest(ingestion):
    w = ingestion

    response = post(
        w,
        "/api/value-review/suggest",
        w["ingestion_payload"],
    )

    assert response.status_code == 400
    assert not w["upload_calls"]
