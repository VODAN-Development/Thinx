"""Optional mapping targets through the generator and the upload gate. Synthetic values only."""

import re

import pytest
from rdflib import Literal, URIRef
from rdflib.namespace import RDF, XSD

from test_thinx_semantic_profile import (  # noqa: F401  (pytest fixtures)
    BASE,
    VERSION,
    assess,
    generated_input,
    semantic_profile,
    valid_graph,
)
from thinx_semantic_profile import HDS, SCHEMA, THINX


FULL_ROW = {
    "TraffickingEvent.date": "2024-05",
    "TraffickingEvent.case_id": "SYN-CASE-07",
    "Location.name": "MockTown",
    "Location.level": "city",
    "Location.transit_point": "MockBorderPost",
    "Location.interview_place": "SyntheticClinic",
    "Location.birth_place": "MockVillage",
    "Location.nationality": "Mockland",
    "Agent.alias": "SyntheticActor987",
    "Agent.role": "Smuggler",
    "Agent.contact_tool": "sms",
    "Interviewee.id": "SyntheticParticipant123",
    "Ransom.amount": 500,
    "Ransom.currency": "usd",
    "Ransom.payment_method": "Mobile money",
}


def generate(inputs, rows):
    from thinx_rdf_generator import generate_rdf

    approved, bundle, _, metadata = inputs

    return generate_rdf(
        dict(approved, rows=rows),
        bundle,
        metadata,
        base_uri=BASE,
        dataset_scope="synthetic-dataset-001",
        version_uri=str(VERSION),
    )


def only_incident(graph):
    return next(graph.subjects(RDF.type, HDS.Incident))


def test_full_row_passes_combined_gate(generated_input, tmp_path):
    result = generate(generated_input, [FULL_ROW])
    _, _, profile, _ = generated_input

    calls = []
    upload = assess(result["graph"], profile, tmp_path, calls)

    assert upload["validation_report"]["can_upload"] is True
    assert len(calls) == 1
    assert result["warnings"] == []


def test_coded_values_and_cdm_terms(generated_input):
    graph = generate(generated_input, [FULL_ROW])["graph"]
    event = only_incident(graph)

    actor = next(graph.objects(event, HDS.involves))
    assert Literal("smuggler") in set(graph.objects(actor, HDS.actorType))
    assert (event, THINX.communicationTool, Literal("sms")) in graph

    ransom = next(graph.objects(event, THINX.ransom))
    assert (ransom, THINX.currency, Literal("USD", datatype=XSD.string)) in graph
    assert (ransom, THINX.paymentMethod, Literal("mobile-money")) in graph
    assert len(set(graph.objects(event, THINX.ransom))) == 1

    precisions = set(graph.objects(None, HDS.locationPrecision))
    assert precisions == {Literal("Settlement")}

    categories = {
        graph.value(a, HDS.locationType)
        for a in graph.subjects(RDF.type, HDS.LocationAssertion)
    }
    assert categories == {
        HDS.incidentLocation,
        HDS.transitLocation,
        HDS.birthPlace,
        HDS.nationalityCountry,
        # Ali begin: Interview place category: the interview place also has its CDM assertion
        HDS.informationObtainedLocation,
        # Ali end: Interview place category
    }


def test_birth_place_belongs_to_the_interviewee(generated_input):
    graph = generate(generated_input, [FULL_ROW])["graph"]
    event = only_incident(graph)
    interviewee = next(graph.objects(event, THINX.interviewee))

    for category in (HDS.birthPlace, HDS.nationalityCountry):
        assertion = next(graph.subjects(HDS.locationType, category))
        assert (assertion, HDS.associatedWith, interviewee) in graph
        assert (event, HDS.hasLocation, assertion) not in graph


def test_protected_values_are_encrypted(generated_input):
    from data_protection import decrypt_value

    graph = generate(generated_input, [FULL_ROW])["graph"]
    event = only_incident(graph)

    case = graph.value(event, THINX.caseNumber)
    assert str(case).startswith("enc:v1:")
    assert decrypt_value(str(case)) == "SYN-CASE-07"

    place = graph.value(event, THINX.interviewPlace)
    assert re.search(r"/place/place-[0-9a-f]{32}$", str(place))
    assert decrypt_value(str(graph.value(place, THINX.interviewLocation))) == "SyntheticClinic"

    plain = graph.serialize(format="nt")
    assert "SyntheticClinic" not in plain
    assert "SYN-CASE-07" not in plain


def test_unknown_values_stay_raw_and_warn(generated_input):
    from data_protection import decrypt_value

    row = dict(
        FULL_ROW,
        **{
            "Agent.role": "boss of the camp",
            "Agent.contact_tool": "carrier pigeon",
            "Ransom.currency": "$",
            "Ransom.payment_method": "gold",
            "Location.level": "street corner",
        },
    )
    result = generate(generated_input, [row])
    graph = result["graph"]
    event = only_incident(graph)
    ransom = graph.value(event, THINX.ransom)
    actor = graph.value(event, HDS.involves)

    assert set(graph.objects(actor, HDS.actorType)) == {Literal("trafficker")}
    assert graph.value(event, THINX.communicationTool) is None
    assert graph.value(ransom, THINX.currency) is None
    assert graph.value(ransom, THINX.paymentMethod) is None
    assert not set(graph.objects(None, HDS.locationPrecision))

    assert decrypt_value(str(graph.value(actor, THINX.actorRoleRaw))) == "boss of the camp"
    assert decrypt_value(str(graph.value(event, THINX.communicationToolRaw))) == "carrier pigeon"
    assert decrypt_value(str(graph.value(ransom, THINX.currencyRaw))) == "$"
    assert decrypt_value(str(graph.value(ransom, THINX.paymentMethodRaw))) == "gold"

    concepts = {w["concept"] for w in result["warnings"]}
    assert concepts == {
        "actor_role",
        "communication_tool",
        "ransom_currency",
        "payment_method",
        "location_level",
    }


def test_raw_values_go_to_the_restricted_graph(generated_input):
    from thinx_named_graph_pipeline import load_classification, prepare_named_graphs

    row = dict(FULL_ROW, **{"Agent.contact_tool": "carrier pigeon"})
    graph = generate(generated_input, [row])["graph"]
    dataset = prepare_named_graphs(graph, str(VERSION))
    restricted = load_classification().restricted_graph(VERSION)

    in_restricted = {
        p for _, p, _, c in dataset.quads((None, None, None, None))
        if getattr(c, "identifier", c) == restricted
    }
    for predicate in (
        THINX.caseNumber,
        THINX.interviewLocation,
        THINX.communicationToolRaw,
    ):
        assert predicate in in_restricted


def placement(graph):
    ### Named graphs each subject ends up in after the split
    from thinx_named_graph_pipeline import prepare_named_graphs

    placed = {}
    for s, _, _, c in prepare_named_graphs(graph, str(VERSION)).quads((None, None, None, None)):
        placed.setdefault(s, set()).add(getattr(c, "identifier", c))
    return placed


def test_birth_place_and_nationality_go_to_the_restricted_graph(generated_input):
    from thinx_named_graph_pipeline import load_classification

    graph = generate(generated_input, [FULL_ROW])["graph"]
    placed = placement(graph)
    restricted = load_classification().restricted_graph(VERSION)

    for category in (HDS.birthPlace, HDS.nationalityCountry):
        assertion = next(graph.subjects(HDS.locationType, category))
        assert placed[assertion] == {restricted}
        place = URIRef(str(graph.value(assertion, HDS.standardisedLocation)))
        assert placed[place] == {restricted}

    for category in (HDS.incidentLocation, HDS.transitLocation):
        assertion = next(graph.subjects(HDS.locationType, category))
        assert placed[assertion] == {VERSION}


def test_birth_place_and_nationality_not_readable_in_the_version_graph(generated_input):
    from rdflib import Graph

    from thinx_named_graph_pipeline import prepare_named_graphs

    graph = generate(generated_input, [FULL_ROW])["graph"]
    public = Graph()
    for s, p, o, c in prepare_named_graphs(graph, str(VERSION)).quads((None, None, None, None)):
        if getattr(c, "identifier", c) == VERSION:
            public.add((s, p, o))

    plain = public.serialize(format="nt")
    assert "MockVillage" not in plain
    assert "Mockland" not in plain
    assert "MockTown" in plain


def test_shared_place_node_stays_in_the_version_graph(generated_input):
    row = dict(FULL_ROW, **{"Location.nationality": "MockTown"})
    graph = generate(generated_input, [row])["graph"]
    placed = placement(graph)
    event = only_incident(graph)

    place = graph.value(event, SCHEMA.location)
    assert placed[place] == {VERSION}
    nationality = next(graph.subjects(HDS.locationType, HDS.nationalityCountry))
    assert VERSION not in placed[nationality]


def test_level_without_incident_location_warns(generated_input):
    row = {
        "TraffickingEvent.date": "2024",
        "Agent.alias": "SyntheticActor987",
        "Location.level": "country",
    }
    approved, bundle, profile, metadata = generated_input
    approved = dict(approved, mandatory_mode="marked")

    result = generate((approved, bundle, profile, metadata), [row])

    assert {"row": 1, "concept": "location_level",
            "message": "Location level without an incident location."} in result["warnings"]


def test_optional_fields_absent_change_nothing(generated_input):
    row = {
        key: value for key, value in FULL_ROW.items()
        if key in ("TraffickingEvent.date", "Location.name", "Agent.alias")
    }
    graph = generate(generated_input, [row])["graph"]

    for predicate in (
        THINX.caseNumber, THINX.interviewPlace, THINX.communicationTool,
        THINX.currency, THINX.paymentMethod, HDS.locationPrecision,
    ):
        assert not set(graph.subject_objects(predicate))

    assert set(graph.objects(None, HDS.locationType)) == {HDS.incidentLocation}
    assert URIRef(BASE + "ransom/") not in set(graph.subjects())


def test_demo_queries_on_two_dataset_versions(generated_input):
    from pathlib import Path

    from rdflib import Dataset, Graph

    from thinx_named_graph_pipeline import prepare_named_graphs
    from thinx_rdf_generator import generate_rdf

    approved, bundle, _, metadata = generated_input
    queries = Path(__file__).resolve().parents[2] / "sparql queries"

    def version_dataset(version, scope, rows):
        meta = Graph()
        for s, p, o in metadata:
            meta.add((
                version if s == VERSION else s, p,
                version if o == VERSION else o,
            ))
        graph = generate_rdf(
            dict(approved, rows=rows), bundle, meta,
            base_uri=BASE, dataset_scope=scope, version_uri=str(version),
        )["graph"]
        return prepare_named_graphs(graph, str(version))

    def row(place, alias):
        return {
            "TraffickingEvent.date": "2024",
            "Location.name": place,
            "Location.transit_point": "MockBorderPost",
            "Agent.alias": alias,
        }

    combined = Dataset()
    for dataset in (
        version_dataset(URIRef(BASE + "dataset/1/version/1"), "synthetic-A",
                        [row("MockTown", "SyntheticActorX"), row("MockCity", "SyntheticActorY")]),
        version_dataset(URIRef(BASE + "dataset/2/version/1"), "synthetic-B",
                        [row("MockTown", "syntheticactorx "), row("MockTown", "SyntheticActorZ")]),
    ):
        for quad in dataset.quads((None, None, None, None)):
            combined.add(quad)

    def run(name):
        text = (queries / name).read_text(encoding="utf-8")
        return [tuple(str(v) for v in r) for r in combined.query(text)]

    assert run("demo_incidents_per_location.rq") == [
        ("MockTown", "3", "2"),
        ("MockCity", "1", "1"),
    ]

    traffickers = run("demo_traffickers_across_datasets.rq")
    assert len(traffickers) == 1
    assert traffickers[0][1:] == ("2", "2")


@pytest.mark.parametrize("text", ["1000-2000 tokens", "about 500 tokens", "-5"])
def test_unreadable_ransom_is_kept_encrypted_and_flagged(generated_input, text):
    from data_protection import decrypt_value
    from thinx_named_graph_pipeline import load_classification, prepare_named_graphs

    result = generate(generated_input, [{**FULL_ROW, "Ransom.amount": text}])
    graph = result["graph"]
    ransom = next(graph.subjects(RDF.type, THINX.Ransom))
    assert graph.value(ransom, THINX.amount) is None
    assert decrypt_value(str(graph.value(ransom, THINX.amountRaw))) == text
    assert any(w["concept"] == "ransom_amount" for w in result["warnings"])
    restricted = load_classification().restricted_graph(VERSION)
    assert (ransom, THINX.amountRaw) in {
        (s, p) for s, p, _, c in prepare_named_graphs(graph, str(VERSION)).quads((None, None, None, None))
        if getattr(c, "identifier", c) == restricted
    }
