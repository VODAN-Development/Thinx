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
        SCHEMA.startDate,
        Literal("2024", datatype=XSD.gYear),
    ))

    graph.add((EVENT, THINX.dateKind, Literal("event")))
    graph.add((EVENT, THINX.datePrecision, Literal("year")))

    graph.add((EVENT, HDS.involves, ACTOR))

    graph.add((ACTOR, RDF.type, PROV.Agent))
    graph.add((ACTOR, RDF.type, THINX.Trafficker))
    graph.add((ACTOR, RDF.type, HDS.Actor))
    graph.add((ACTOR, RDF.type, HDS.Person))

    graph.add((
        ACTOR, HDS.actorType, Literal("trafficker")
    ))

    graph.add((EVENT, SCHEMA.location, PLACE))
    graph.add((PLACE, RDF.type, DCTERMS.Location))
    graph.add((PLACE, RDFS.label, Literal("MockTown")))

    assertion = URIRef(BASE + "location-assertion/1")

    graph.add((assertion, RDF.type, HDS.LocationAssertion))
    graph.add((assertion, RDFS.label, Literal("MockTown")))
    graph.add((assertion, HDS.locationType, HDS.incidentLocation))

    graph.add((
        assertion,
        HDS.standardisedLocation,
        Literal(str(PLACE), datatype=XSD.string),
    ))

    graph.add((
        assertion, HDS.associatedEventOrStage, EVENT
    ))

    graph.add((EVENT, HDS.hasLocation, assertion))

    graph.add((EVENT, DCTERMS.isPartOf, VERSION))

    graph.add((VERSION, RDF.type, DCAT.Dataset))
    graph.add((VERSION, RDF.type, THINX.DatasetVersion))

    # Synthetic consent metadata: tests only.
    graph.add((VERSION, THINX.underConsent, CONSENT))
    graph.add((CONSENT, RDF.type, DPV.Consent))
    graph.add((CONSENT, THINX.dataOwner, OWNER))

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


def test_shared_date_rule_rejects_invalid_string(
    valid_graph, semantic_profile, tmp_path
):
    _, profile = semantic_profile
    calls = []

    valid_graph.add((
        EVENT,
        SCHEMA.startDate,
        Literal("not a valid date", datatype=XSD.string),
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


# Ali begin: Optional consent: a missing consent warns, a second one still blocks
def test_missing_consent_warns_without_blocking(
    valid_graph, semantic_profile, tmp_path
):
    _, profile = semantic_profile
    calls = []

    valid_graph.remove((
        VERSION, THINX.underConsent, CONSENT
    ))

    result = assess(valid_graph, profile, tmp_path, calls)

    assert result["validation_report"]["can_upload"] is True
    assert len(calls) == 1


def second_consent(graph):
    other = URIRef(BASE + "consent/other")
    graph.add((other, RDF.type, DPV.Consent))
    graph.add((other, THINX.dataOwner, OWNER))
    graph.add((VERSION, THINX.underConsent, other))


def test_second_consent_blocks_upload(
    valid_graph, semantic_profile, tmp_path
):
    _, profile = semantic_profile
    calls = []

    second_consent(valid_graph)

    with pytest.raises(DT3UploadBlocked):
        assess(valid_graph, profile, tmp_path, calls)

    assert not calls
# Ali end: Optional consent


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


@pytest.fixture
def generated_input(semantic_profile, valid_graph, monkeypatch):
    from cryptography.fernet import Fernet
    import data_protection

    monkeypatch.setenv(
        "DATA_ENCRYPTION_KEY",
        Fernet.generate_key().decode()
    )

    monkeypatch.setenv(
        "ID_HMAC_KEY",
        "synthetic-test-key-not-for-production-12345"
    )

    monkeypatch.setattr(data_protection, "_fernet", None)

    bundle, profile = semantic_profile

    metadata = Graph()

    for subject in (VERSION, CONSENT, OWNER, PURPOSE):
        for triple in valid_graph.triples((subject, None, None)):
            metadata.add(triple)

    approved = {
        "mandatory_mode": "strict",
        "require_interviewee": False,
        "date_kind": "event",
        "interview_date_approved": False,
        "rows": [{
            "TraffickingEvent.date": "2024",
            "Location.name": "MockTown",
            "Agent.alias": "SyntheticActor987",
            "Interviewee.id": "SyntheticParticipant123",
            "Ransom.amount": 500,
        }],
    }

    return approved, bundle, profile, metadata


def generate_for_test(inputs):
    from thinx_rdf_generator import generate_rdf

    approved, bundle, _, metadata = inputs

    return generate_rdf(
        approved,
        bundle,
        metadata,
        base_uri=BASE,
        dataset_scope="synthetic-dataset-001",
        version_uri=str(VERSION),
    )


def test_generated_rdf_passes_combined_gate(
    generated_input, tmp_path
):
    result = generate_for_test(generated_input)
    _, _, profile, _ = generated_input

    calls = []

    upload = assess(
        result["graph"], profile, tmp_path, calls
    )

    assert upload["validation_report"]["can_upload"] is True
    assert len(calls) == 1
    assert result["row_count"] == 1


def test_sensitive_values_are_encrypted(generated_input):
    from data_protection import decrypt_value

    graph = generate_for_test(generated_input)["graph"]

    actor = next(
        graph.subjects(RDF.type, THINX.Trafficker)
    )

    ciphertext = str(graph.value(actor, HDS.alias))

    assert ciphertext.startswith("enc:v1:gAAAA")
    assert decrypt_value(ciphertext) == "SyntheticActor987"

    serialized = graph.serialize(format="turtle")

    assert "SyntheticActor987" not in serialized
    assert "SyntheticParticipant123" not in serialized
    assert "MockTown" in serialized


def test_actor_identifier_is_stable(generated_input):
    first = generate_for_test(generated_input)["graph"]
    second = generate_for_test(generated_input)["graph"]

    actors1 = set(first.subjects(RDF.type, THINX.Trafficker))
    actors2 = set(second.subjects(RDF.type, THINX.Trafficker))

    assert actors1 == actors2
    assert len(actors1) == 1

    actor = str(next(iter(actors1)))
    assert "/actor/actor-" in actor


def test_interviewee_remains_neutral(generated_input):
    graph = generate_for_test(generated_input)["graph"]

    interviewee = next(
        graph.subjects(RDF.type, THINX.Interviewee)
    )

    assert (interviewee, RDF.type, PROV.Agent) in graph
    assert not list(graph.subjects(HDS.reportedBy, interviewee))


def test_interview_date_is_not_event_date(generated_input):
    approved, _, _, _ = generated_input

    approved["date_kind"] = "interview"
    approved["interview_date_approved"] = True

    graph = generate_for_test(generated_input)["graph"]

    event = next(graph.subjects(RDF.type, HDS.Incident))

    assert graph.value(
        event, THINX.interviewDate
    ) == Literal("2024", datatype=XSD.gYear)

    assert graph.value(event, THINX.eventDate) is None
    assert graph.value(event, SCHEMA.startDate) is None


@pytest.mark.parametrize("target", [
    "TraffickingEvent.date",
    "Location.name",
    "Agent.alias",
])
def test_strict_row_rejects_missing_value(
    generated_input, target
):
    approved, _, _, _ = generated_input

    approved["rows"][0][target] = None

    with pytest.raises(ValueError, match="missing"):
        generate_for_test(generated_input)


def test_marked_row_preserves_missing_information(
    generated_input,
):
    approved, _, _, _ = generated_input

    approved["mandatory_mode"] = "marked"
    approved["rows"][0]["Location.name"] = None

    result = generate_for_test(generated_input)

    assert any(
        warning["concept"] == "incident_location"
        for warning in result["warnings"]
    )

    graph = result["graph"]

    incidents = list(graph.subjects(RDF.type, HDS.Incident))

    assert len(incidents) == 1

    event = incidents[0]

    assert not list(graph.objects(event, SCHEMA.location))

    assert (
        event,
        THINX.missingConcept,
        Literal("incident_location"),
    ) in graph


def test_unsupported_field_is_not_silently_discarded(
    generated_input,
):
    approved, _, _, _ = generated_input

    approved["rows"][0]["Attribute.id"] = "unsupported-id"

    with pytest.raises(ValueError, match="unsupported approved target"):
        generate_for_test(generated_input)


def test_sensitive_triples_are_in_restricted_graph(
    generated_input,
):
    from thinx_named_graph_pipeline import prepare_named_graphs
    from sensitivity import Classification

    graph = generate_for_test(generated_input)["graph"]

    dataset = prepare_named_graphs(graph, str(VERSION))

    restricted = Classification.restricted_graph(VERSION)

    actor = next(
        graph.subjects(RDF.type, THINX.Trafficker)
    )

    ciphertext = graph.value(actor, HDS.alias)

    assert (
        actor, HDS.alias, ciphertext
    ) in dataset.graph(restricted)

    assert (
        actor, HDS.alias, ciphertext
    ) not in dataset.graph(VERSION)


def test_event_location_remains_in_version_graph(
    generated_input,
):
    from thinx_named_graph_pipeline import prepare_named_graphs

    graph = generate_for_test(generated_input)["graph"]

    dataset = prepare_named_graphs(graph, str(VERSION))

    event = next(
        graph.subjects(RDF.type, HDS.Incident)
    )

    location = graph.value(event, SCHEMA.location)

    assert (
        event, SCHEMA.location, location
    ) in dataset.graph(VERSION)

    assert (
        location, RDFS.label, Literal("MockTown")
    ) in dataset.graph(VERSION)


def test_restricted_graph_has_dpv_metadata(
    generated_input,
):
    from thinx_named_graph_pipeline import prepare_named_graphs
    from sensitivity import Classification

    graph = generate_for_test(generated_input)["graph"]

    dataset = prepare_named_graphs(graph, str(VERSION))

    restricted = Classification.restricted_graph(VERSION)

    public = dataset.graph(VERSION)

    assert (
        restricted,
        RDF.type,
        THINX.RestrictedGraph,
    ) in public

    assert (
        restricted,
        THINX.sensitivityLevel,
        THINX.HighlySensitive,
    ) in public

    assert list(
        public.objects(restricted, DPV.hasPersonalData)
    )

    assert list(
        public.objects(restricted, DPV.hasTechnicalMeasure)
    )


def test_validated_nquads_upload(generated_input):
    import hashlib

    from rdflib import Dataset

    from thinx_named_graph_pipeline import (
        validated_named_graph_upload,
    )

    graph = generate_for_test(generated_input)["graph"]

    _, _, profile, _ = generated_input

    calls = []

    def upload(payload):
        calls.append(payload)
        return {"success": True}

    result = validated_named_graph_upload(
        graph,
        profile,
        upload,
        version_uri=str(VERSION),
    )

    assert len(calls) == 1

    assert result["validation_report"]["can_upload"] is True

    assert result["named_graph_counts"][
        "restricted_graph_triples"
    ] > 0

    assert result["payload_sha256"] == hashlib.sha256(
        calls[0]
    ).hexdigest()

    dataset = Dataset()
    dataset.parse(data=calls[0], format="nquads")

    assert len(dataset) > 0

    assert b"SyntheticActor987" not in calls[0]


def test_plaintext_blocks_named_graph_upload(
    generated_input,
):
    from thinx_named_graph_pipeline import (
        validated_named_graph_upload,
    )

    graph = generate_for_test(generated_input)["graph"]

    _, _, profile, _ = generated_input

    actor = next(
        graph.subjects(RDF.type, THINX.Trafficker)
    )

    graph.add((
        actor, THINX.alias, Literal("Plaintext actor")
    ))

    calls = []

    with pytest.raises(
        ValueError, match="Unprotected sensitive"
    ):
        validated_named_graph_upload(
            graph,
            profile,
            calls.append,
            version_uri=str(VERSION),
        )

    assert not calls


def test_invalid_consent_blocks_named_graph_upload(
    generated_input,
):
    from thinx_named_graph_pipeline import (
        validated_named_graph_upload,
    )

    graph = generate_for_test(generated_input)["graph"]

    _, _, profile, _ = generated_input

    # Ali begin: Optional consent: a second consent is the invalid case now
    second_consent(graph)
    # Ali end: Optional consent

    calls = []

    with pytest.raises(DT3UploadBlocked):
        validated_named_graph_upload(
            graph,
            profile,
            calls.append,
            version_uri=str(VERSION),
        )

    assert not calls


def test_official_location_assertion_generated(generated_input):
    graph = generate_for_test(generated_input)["graph"]

    event = next(graph.subjects(RDF.type, HDS.Incident))
    place = graph.value(event, SCHEMA.location)
    assertion = graph.value(event, HDS.hasLocation)

    assert assertion is not None
    assert assertion != place

    assert (
        assertion, RDF.type, HDS.LocationAssertion
    ) in graph

    assert (
        assertion, HDS.locationType, HDS.incidentLocation
    ) in graph

    assert (
        assertion,
        HDS.standardisedLocation,
        Literal(str(place), datatype=XSD.string),
    ) in graph

    assert (
        assertion, HDS.associatedEventOrStage, event
    ) in graph


def test_location_assertions_share_geographical_identifier(
    generated_input,
):
    approved, _, _, _ = generated_input

    second_row = dict(approved["rows"][0])
    second_row["Location.name"] = " mocktown "
    approved["rows"].append(second_row)

    graph = generate_for_test(generated_input)["graph"]

    events = set(graph.subjects(RDF.type, HDS.Incident))

    assert len(events) == 2

    places = {
        graph.value(event, SCHEMA.location)
        for event in events
    }

    assertions = {
        graph.value(event, HDS.hasLocation)
        for event in events
    }

    assert len(places) == 1
    assert len(assertions) == 2
    assert None not in assertions

    shared_place = next(iter(places))

    for assertion in assertions:
        assert graph.value(
            assertion, HDS.standardisedLocation
        ) == Literal(
            str(shared_place), datatype=XSD.string
        )


def test_location_precision_and_status_not_invented(
    generated_input,
):
    graph = generate_for_test(generated_input)["graph"]

    assertion = next(
        graph.subjects(RDF.type, HDS.LocationAssertion)
    )

    assert graph.value(
        assertion, HDS.locationPrecision
    ) is None

    assert graph.value(
        assertion, HDS.locationStatus
    ) is None


def test_missing_location_role_blocks_upload(
    generated_input, tmp_path
):
    graph = generate_for_test(generated_input)["graph"]

    _, _, profile, _ = generated_input

    assertion = next(
        graph.subjects(RDF.type, HDS.LocationAssertion)
    )

    graph.remove((assertion, HDS.locationType, None))

    calls = []

    with pytest.raises(DT3UploadBlocked):
        assess(graph, profile, tmp_path, calls)

    assert not calls


def test_missing_location_assertion_blocks_upload(
    generated_input, tmp_path
):
    graph = generate_for_test(generated_input)["graph"]

    _, _, profile, _ = generated_input

    for assertion in list(
        graph.subjects(RDF.type, HDS.LocationAssertion)
    ):
        graph.remove((None, HDS.hasLocation, assertion))
        graph.remove((assertion, None, None))

    calls = []

    with pytest.raises(DT3UploadBlocked):
        assess(graph, profile, tmp_path, calls)

    assert not calls


def test_hds_alias_is_classified_as_highly_sensitive():
    from thinx_named_graph_pipeline import load_classification

    rules = load_classification()

    assert rules.is_highly_sensitive(HDS.alias)
    assert rules.must_be_encrypted(HDS.alias)


def test_encrypted_hds_alias_is_restricted(generated_input):
    from data_protection import decrypt_value
    from sensitivity import Classification
    from thinx_named_graph_pipeline import validated_named_graph_upload
    from rdflib import Dataset

    graph = generate_for_test(generated_input)["graph"]

    actor = next(
        graph.subjects(RDF.type, THINX.Trafficker)
    )

    ciphertext = graph.value(actor, HDS.alias)



    _, _, profile, _ = generated_input

    calls = []

    def upload(payload):
        calls.append(payload)
        return {"success": True}

    result = validated_named_graph_upload(
        graph,
        profile,
        upload,
        version_uri=str(VERSION),
    )

    assert result["validation_report"]["can_upload"]
    assert len(calls) == 1

    dataset = Dataset()
    dataset.parse(data=calls[0], format="nquads")

    restricted = Classification.restricted_graph(VERSION)

    assert (
        actor, HDS.alias, ciphertext
    ) in dataset.graph(restricted)

    assert (
        actor, HDS.alias, ciphertext
    ) not in dataset.graph(VERSION)

    assert decrypt_value(str(ciphertext)) == "SyntheticActor987"
    assert b"SyntheticActor987" not in calls[0]


def test_plaintext_hds_alias_is_blocked(
    generated_input, tmp_path
):
    from thinx_named_graph_pipeline import validated_named_graph_upload

    graph = generate_for_test(generated_input)["graph"]

    actor = next(
        graph.subjects(RDF.type, THINX.Trafficker)
    )

    graph.add((
        actor, HDS.alias, Literal("Synthetic plaintext alias")
    ))

    _, _, profile, _ = generated_input

    calls = []

    with pytest.raises(
        ValueError, match="Unprotected sensitive"
    ):
        validated_named_graph_upload(
            graph,
            profile,
            calls.append,
            version_uri=str(VERSION),
        )

    assert not calls

    # Independently verify the SHACL protection layer.
    with pytest.raises(DT3UploadBlocked):
        assess(graph, profile, tmp_path, calls)

    assert not calls


def test_hds_alias_feedback_does_not_expose_values():
    import json
    from dt3_public_feedback import public_validation_report

    report = public_validation_report({
        "can_upload": False,
        "issues": [{
            "severity": "Violation",
            "property_uri": str(HDS.alias),
            "value": "PRIVATE_ALIAS_SENTINEL",
            "message": "PRIVATE_MESSAGE_SENTINEL",
        }],
    })

    assert report["status"] == "blocked"
    assert report["issues"][0]["code"] == "PROTECTION_INVALID"
    assert "PRIVATE_" not in json.dumps(report)


def test_generated_actor_uses_shared_hds_model(generated_input):
    graph = generate_for_test(generated_input)["graph"]

    actor = next(
        graph.subjects(RDF.type, THINX.Trafficker)
    )

    assert (actor, RDF.type, HDS.Actor) in graph
    assert (actor, RDF.type, HDS.Person) in graph
    assert (actor, RDF.type, PROV.Agent) in graph

    assert (
        actor,
        HDS.sensitivity,
        HDS.SensitiveDataInstance,
    ) in graph

    assert graph.value(
        actor, HDS.alias
    ) is not None

    assert graph.value(
        actor, URIRef("https://thinx.example/ns#alias")
    ) is None


def test_generated_incident_uses_shared_date_property(
    generated_input,
):
    graph = generate_for_test(generated_input)["graph"]

    event = next(
        graph.subjects(RDF.type, HDS.Incident)
    )

    assert graph.value(
        event, SCHEMA.startDate
    ) == Literal("2024", datatype=XSD.gYear)

    assert graph.value(
        event, THINX.eventDate
    ) is None

    assert graph.value(
        event, THINX.datePrecision
    ) == Literal("year")


def test_missing_shared_actor_type_blocks_upload(
    generated_input, tmp_path
):
    graph = generate_for_test(generated_input)["graph"]

    _, _, profile, _ = generated_input

    actor = next(
        graph.subjects(RDF.type, THINX.Trafficker)
    )

    graph.remove((actor, RDF.type, HDS.Actor))

    calls = []

    with pytest.raises(DT3UploadBlocked):
        assess(graph, profile, tmp_path, calls)

    assert not calls


def test_reviewed_values_enter_validated_rdf(generated_input):
    import copy

    from data_protection import decrypt_value
    from thinx_rdf_generator import generate_rdf
    from thinx_named_graph_pipeline import (
        validated_named_graph_upload,
    )
    from sensitivity import Classification
    from rdflib import Dataset

    approved, bundle, profile, metadata = generated_input

    approved["rows"][0]["TraffickingEvent.date"] = "15 April 2024"
    approved["rows"][0]["Attribute.type"] = "Mobile phone taken away"

    original = copy.deepcopy(approved)

    generated = generate_rdf(
        approved,
        bundle,
        metadata,
        base_uri=BASE,
        dataset_scope="synthetic-review",
        version_uri=str(VERSION),
        accepted_values={
            "1:TraffickingEvent.date": "2024-04-15",
            "1:Attribute.type": "Phone confiscation",
        },
    )

    assert approved == original

    graph = generated["graph"]
    event = next(graph.subjects(RDF.type, HDS.Incident))

    assert graph.value(
        event, SCHEMA.startDate
    ) == Literal("2024-04-15", datatype=XSD.date)

    assert graph.value(
        event, HDS.incidentCharacteristic
    ) == HDS.coercionPhoneConfiscation

    raw = graph.value(
        event, THINX.rawIncidentCharacteristic
    )

    assert decrypt_value(str(raw)) == "Mobile phone taken away"

    raw_date = graph.value(event, THINX.rawDate)

    assert decrypt_value(str(raw_date)) == "15 April 2024"

    calls = []

    def upload(payload):
        calls.append(payload)
        return {"success": True}

    result = validated_named_graph_upload(
        graph,
        profile,
        upload,
        version_uri=str(VERSION),
    )

    assert result["validation_report"]["can_upload"]
    assert len(calls) == 1

    dataset = Dataset()
    dataset.parse(data=calls[0], format="nquads")

    restricted = dataset.graph(
        Classification.restricted_graph(VERSION)
    )

    public = dataset.graph(VERSION)

    link = (
        event,
        HDS.incidentCharacteristic,
        HDS.coercionPhoneConfiscation,
    )

    assert link in restricted
    assert link not in public

    assert (
        event, THINX.rawIncidentCharacteristic, raw
    ) in restricted

    assert (
        event, THINX.rawDate, raw_date
    ) in restricted

    assert b"Mobile phone taken away" not in calls[0]
    assert b"15 April 2024" not in calls[0]


def test_rejected_values_remain_unmapped(generated_input):
    from data_protection import decrypt_value

    approved, _, _, _ = generated_input

    approved["rows"][0]["TraffickingEvent.date"] = "Spring 2024"
    approved["rows"][0]["Attribute.type"] = "Unknown source code"

    result = generate_for_test(generated_input)

    graph = result["graph"]

    event = next(graph.subjects(RDF.type, HDS.Incident))

    assert graph.value(event, SCHEMA.startDate) is None
    assert graph.value(event, HDS.incidentCharacteristic) is None

    raw = graph.value(
        event, THINX.rawIncidentCharacteristic
    )

    assert decrypt_value(str(raw)) == "Unknown source code"

    assert any(
        item["concept"] == "incident_characteristic"
        for item in result["warnings"]
    )


def test_known_characteristic_uses_cdm_concept(generated_input):
    approved, _, _, _ = generated_input

    approved["rows"][0]["Attribute.type"] = "Detention"

    graph = generate_for_test(generated_input)["graph"]

    event = next(graph.subjects(RDF.type, HDS.Incident))

    assert graph.value(
        event, HDS.incidentCharacteristic
    ) == HDS.coercionDetention


# Ali begin: Unresolved marker test: only a raw characteristic without a CDM class is marked
@pytest.mark.parametrize("value, marked", [
    ("Unknown source code", True),
    ("Detention", False),
])
def test_unresolved_characteristic_is_marked(generated_input, value, marked):
    approved, _, _, _ = generated_input

    approved["rows"][0]["Attribute.type"] = value

    graph = generate_for_test(generated_input)["graph"]

    event = next(graph.subjects(RDF.type, HDS.Incident))
    marker = (
        event, THINX.unresolvedConcept,
        Literal("incident_characteristic"),
    )

    assert (marker in graph) == marked
# Ali end: Unresolved marker test


def test_missing_characteristic_is_not_inferred(generated_input):
    approved, _, _, _ = generated_input

    approved["rows"][0]["Attribute.type"] = None

    result = generate_for_test(generated_input)

    graph = result["graph"]

    event = next(graph.subjects(RDF.type, HDS.Incident))

    assert graph.value(event, HDS.incidentCharacteristic) is None

    assert any(
        item["concept"] == "incident_characteristic"
        for item in result["warnings"]
    )


def test_invalid_accepted_value_cannot_enter_rdf(generated_input):
    from thinx_rdf_generator import generate_rdf

    approved, bundle, _, metadata = generated_input

    approved["rows"][0]["Attribute.type"] = "Unknown source code"

    with pytest.raises(ValueError, match="Invalid accepted value"):
        generate_rdf(
            approved,
            bundle,
            metadata,
            base_uri=BASE,
            dataset_scope="synthetic-review",
            version_uri=str(VERSION),
            accepted_values={
                "1:Attribute.type": "Invented concept"
            },
        )


def test_hds_characteristics_are_masked_for_unprivileged_user():
    from data_protection import protect_results

    source = [{"characteristic": str(HDS.coercionBeating)}]

    result = protect_results(
        source,
        {"is_admin": False, "can_view_sensitive": False}
    )

    assert result == [{"characteristic": "<restricted>"}]
