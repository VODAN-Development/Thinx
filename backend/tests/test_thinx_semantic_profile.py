"""Integration tests for the pinned HDS and combined SHACL profile."""

import pytest

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS, SH, XSD, DCTERMS, FOAF

from thinx_semantic_profile import (
    HDS,
    THINX,
    DPV,
    PROV,
    DCAT,
    SCHEMA,
    load_semantic_profile,
    required_classes,
)

from dt3_immutable_upload import upload_validated_bytes
from dt3_preupload_flow import DT3UploadBlocked


BASE = "https://example.test/resource/"

EVENT = URIRef(BASE + "incident/1")
ACTOR = URIRef(BASE + "actor/actor-" + "a" * 32)
PLACE = URIRef(BASE + "location/1")
VERSION = URIRef(BASE + "dataset/1/version/1")
CONSENT = URIRef(BASE + "consent/1")
OWNER = URIRef(BASE + "owner/1")
PURPOSE = URIRef(BASE + "purpose/1")


@pytest.fixture(scope="module")
def semantic_profile():
    return load_semantic_profile()


@pytest.fixture
def valid_graph(semantic_profile):
    bundle, _ = semantic_profile

    graph = Graph()
    graph += bundle.ontology

    graph.add((EVENT, RDF.type, HDS.Incident))
    graph.add((EVENT, HDS.incidentDomain, HDS.humanTrafficking))

    graph.add((
        EVENT,
        THINX.eventDate,
        Literal("2024", datatype=XSD.gYear),
    ))

    graph.add((EVENT, THINX.dateKind, Literal("event")))
    graph.add((EVENT, THINX.datePrecision, Literal("year")))

    graph.add((EVENT, HDS.involves, ACTOR))

    graph.add((ACTOR, RDF.type, PROV.Agent))
    graph.add((ACTOR, RDF.type, THINX.Trafficker))

    graph.add((
        ACTOR, HDS.actorType, Literal("trafficker")
    ))

    graph.add((EVENT, SCHEMA.location, PLACE))
    graph.add((PLACE, RDF.type, DCTERMS.Location))
    graph.add((PLACE, RDFS.label, Literal("MockTown")))

    graph.add((EVENT, DCTERMS.isPartOf, VERSION))

    graph.add((VERSION, RDF.type, DCAT.Dataset))
    graph.add((VERSION, RDF.type, THINX.DatasetVersion))

    # Synthetic consent metadata: tests only.
    graph.add((VERSION, THINX.underConsent, CONSENT))
    graph.add((CONSENT, RDF.type, DPV.Consent))

    graph.add((VERSION, THINX.dataOwner, OWNER))
    graph.add((OWNER, RDF.type, PROV.Agent))

    graph.add((VERSION, DPV.hasPurpose, PURPOSE))
    graph.add((PURPOSE, RDF.type, DPV.Purpose))

    return graph


def assess(graph, profile, tmp_path, calls):
    data_path = tmp_path / "data.ttl"
    shapes_path = tmp_path / "shapes.ttl"

    graph.serialize(destination=data_path, format="turtle")
    profile.serialize(destination=shapes_path, format="turtle")

    def mock_upload(rdf_bytes):
        calls.append(rdf_bytes)
        return {"success": True}

    return upload_validated_bytes(
        data_path,
        shapes_path,
        mock_upload,
        required_class_iris=required_classes(),
    )


def test_combined_profile_contains_official_shapes(
    semantic_profile,
):
    bundle, combined = semantic_profile

    assert len(bundle.ontology) > 0
    assert len(bundle.shapes) > 0

    assert set(bundle.shapes).issubset(set(combined))

    assert len(combined) > len(bundle.shapes)

    for class_iri in required_classes():
        assert any(
            combined.subjects(
                SH.targetClass, URIRef(class_iri)
            )
        )


def test_year_only_date_passes_combined_profile(
    valid_graph, semantic_profile, tmp_path
):
    _, profile = semantic_profile
    calls = []

    result = assess(
        valid_graph, profile, tmp_path, calls
    )

    assert result["validation_report"]["can_upload"] is True
    assert len(calls) == 1

    assert calls[0] == (
        tmp_path / "data.ttl"
    ).read_bytes()


def test_official_datetime_rule_remains_enforced(
    valid_graph, semantic_profile, tmp_path
):
    _, profile = semantic_profile
    calls = []

    valid_graph.add((
        EVENT,
        SCHEMA.startDate,
        Literal("2024", datatype=XSD.gYear),
    ))

    with pytest.raises(DT3UploadBlocked):
        assess(valid_graph, profile, tmp_path, calls)

    assert not calls


def test_plaintext_actor_name_blocks_upload(
    valid_graph, semantic_profile, tmp_path
):
    _, profile = semantic_profile
    calls = []

    valid_graph.add((
        ACTOR,
        FOAF.name,
        Literal("Synthetic plaintext name"),
    ))

    with pytest.raises(DT3UploadBlocked):
        assess(valid_graph, profile, tmp_path, calls)

    assert not calls


def test_missing_consent_blocks_upload(
    valid_graph, semantic_profile, tmp_path
):
    _, profile = semantic_profile
    calls = []

    valid_graph.remove((
        VERSION, THINX.underConsent, CONSENT
    ))

    with pytest.raises(DT3UploadBlocked):
        assess(valid_graph, profile, tmp_path, calls)

    assert not calls


def test_missing_purpose_warns_without_blocking(
    valid_graph, semantic_profile, tmp_path
):
    _, profile = semantic_profile
    calls = []

    valid_graph.remove((
        VERSION, DPV.hasPurpose, PURPOSE
    ))

    result = assess(
        valid_graph, profile, tmp_path, calls
    )

    assert result["validation_report"]["can_upload"] is True
    assert len(calls) == 1


def test_missing_required_actor_blocks_upload(
    valid_graph, semantic_profile, tmp_path
):
    _, profile = semantic_profile
    calls = []

    valid_graph.remove((EVENT, HDS.involves, ACTOR))
    valid_graph.remove((ACTOR, None, None))

    with pytest.raises(DT3UploadBlocked):
        assess(valid_graph, profile, tmp_path, calls)

    assert not calls
