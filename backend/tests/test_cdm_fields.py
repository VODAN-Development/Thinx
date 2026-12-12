# Coding-sheet headings mapped onto HDS CDM fields: RDF output, warnings, gate and graph placement. Synthetic values only.

from rdflib import Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD

from test_ali_etl_optional_fields import (
    FULL_ROW,
    VERSION,
    generate,
    only_incident,
    placement,
)
from test_thinx_semantic_profile import (  # noqa: F401  (pytest fixtures)
    assess,
    generated_input,
    semantic_profile,
    valid_graph,
)
from thinx_semantic_profile import HDS, THINX


CDM_ROW = dict(
    FULL_ROW,
    **{
        "TraffickingEvent.reported_at": "2024-06-15",
        "Agent.nationality": "Mockistan",
        "TraffickingEvent.interview_mode": "Face-to-face",
        "TraffickingEvent.informant_type": "Participant",
        "TraffickingEvent.victim_age": "17",
    },
)


def concepts(result):
    return [w["concept"] for w in result["warnings"]]


def restricted():
    from thinx_named_graph_pipeline import load_classification

    return load_classification().restricted_graph(VERSION)


def test_full_row_passes_gate_without_warnings(generated_input, tmp_path):
    result = generate(generated_input, [CDM_ROW])
    _, _, profile, _ = generated_input

    assert result["warnings"] == []
    upload = assess(result["graph"], profile, tmp_path, [])
    assert upload["validation_report"]["can_upload"] is True
    assert upload["validation_report"]["counts"]["Warning"] == 0


def test_reported_date_takes_full_dates_only(generated_input):
    graph = generate(generated_input, [CDM_ROW])["graph"]
    assert graph.value(only_incident(graph), HDS.reportedAt) == Literal("2024-06-15", datatype=XSD.date)

    result = generate(generated_input, [dict(CDM_ROW, **{"TraffickingEvent.reported_at": "2024-06"})])
    assert result["graph"].value(only_incident(result["graph"]), HDS.reportedAt) is None
    assert concepts(result) == ["reported_at"]


def test_trafficker_nationality_is_a_restricted_assertion_of_the_trafficker(generated_input):
    graph = generate(generated_input, [CDM_ROW])["graph"]
    event = only_incident(graph)
    trafficker = next(a for a in graph.objects(event, HDS.involves) if (a, RDF.type, THINX.Trafficker) in graph)

    assertion = next(
        a for a in graph.subjects(HDS.associatedWith, trafficker)
        if graph.value(a, HDS.locationType) == HDS.nationalityCountry
    )
    assert str(graph.value(assertion, RDFS.label)) == "Mockistan"
    assert placement(graph)[assertion] == {restricted()}

    ### The place node that holds the country name goes with it
    country = URIRef(str(graph.value(assertion, HDS.standardisedLocation)))
    assert placement(graph)[country] == {restricted()}


def test_trafficker_nationality_without_trafficker_warns(generated_input):
    ### Marked mode: strict mode already stops a row without a trafficker
    approved, bundle, profile, metadata = generated_input
    row = {k: v for k, v in CDM_ROW.items() if k != "Agent.alias"}
    result = generate(
        (dict(approved, mandatory_mode="marked"), bundle, profile, metadata), [row]
    )
    assert "trafficker_nationality" in concepts(result)


def test_interview_mode_becomes_cdm_source_type(generated_input):
    for mode, expected in (("Face-to-face", "Personal meeting"), ("phone", "Phone conversation"), ("WhatsApp", "WhatsApp")):
        graph = generate(generated_input, [dict(CDM_ROW, **{"TraffickingEvent.interview_mode": mode})])["graph"]
        source = graph.value(only_incident(graph), HDS.informationSource)
        assert (source, RDF.type, HDS.InformationSource) in graph
        assert str(graph.value(source, HDS.sourceType)) == expected

    result = generate(generated_input, [dict(CDM_ROW, **{"TraffickingEvent.interview_mode": "carrier pigeon"})])
    assert result["graph"].value(only_incident(result["graph"]), HDS.informationSource) is None
    assert concepts(result) == ["interview_mode"]


def test_interviewee_type_sets_basis_of_knowledge(generated_input):
    graph = generate(generated_input, [CDM_ROW])["graph"]
    event = only_incident(graph)
    interviewee = graph.value(event, THINX.interviewee)

    assert graph.value(event, HDS.hasInformationSource) == interviewee
    assert (interviewee, RDF.type, HDS.Person) in graph
    assert str(graph.value(interviewee, HDS.basisOfKnowledge)) == "Personal experience"

    result = generate(generated_input, [dict(CDM_ROW, **{"TraffickingEvent.informant_type": "Expert"})])
    assert result["graph"].value(only_incident(result["graph"]), HDS.hasInformationSource) is None
    assert result["warnings"] == []

    result = generate(generated_input, [dict(CDM_ROW, **{"TraffickingEvent.informant_type": "neighbour"})])
    assert concepts(result) == ["interviewee_type"]


def test_age_becomes_victim_group_age_range(generated_input):
    graph = generate(generated_input, [CDM_ROW])["graph"]
    event = only_incident(graph)
    group = next(a for a in graph.objects(event, HDS.involves) if (a, RDF.type, HDS.VictimGroup) in graph)

    assert str(graph.value(group, HDS.ageRange)) == "12-17"
    ### The row's actor role stays with the trafficker
    assert set(graph.objects(group, HDS.actorType)) == {Literal("victim")}

    for age, band in ((4, "Under 5"), ("60 years", "60 and over"), (24.0, "18-24")):
        graph = generate(generated_input, [dict(CDM_ROW, **{"TraffickingEvent.victim_age": age})])["graph"]
        assert str(next(graph.objects(None, HDS.ageRange))) == band

    result = generate(generated_input, [dict(CDM_ROW, **{"TraffickingEvent.victim_age": "adult"})])
    assert not set(result["graph"].objects(None, HDS.ageRange))
    assert concepts(result) == ["age"]


def test_age_range_only_when_the_interviewee_is_the_victim(generated_input):
    graph = generate(generated_input, [dict(CDM_ROW, **{"TraffickingEvent.informant_type": "Victim"})])["graph"]
    assert str(next(graph.objects(None, HDS.ageRange))) == "12-17"

    ### Experts, resource persons and witnesses: left empty without a warning
    for kind in ("Expert", "Resource person", "Witness", "Professional"):
        result = generate(generated_input, [dict(CDM_ROW, **{"TraffickingEvent.informant_type": kind})])
        assert not set(result["graph"].objects(None, HDS.ageRange))
        assert (None, RDF.type, HDS.VictimGroup) not in result["graph"]
        assert "age" not in concepts(result)

    ### No interviewee type: left out with a warning
    row = {k: v for k, v in CDM_ROW.items() if k != "TraffickingEvent.informant_type"}
    result = generate(generated_input, [row])
    assert not set(result["graph"].objects(None, HDS.ageRange))
    assert concepts(result) == ["age"]


def test_interview_place_assertion_is_restricted_and_names_no_place(generated_input):
    graph = generate(generated_input, [CDM_ROW])["graph"]
    event = only_incident(graph)
    assertion = next(graph.subjects(HDS.locationType, HDS.informationObtainedLocation))

    place = graph.value(event, THINX.interviewPlace)
    assert str(graph.value(assertion, HDS.standardisedLocation)) == str(place)
    assert graph.value(assertion, RDFS.label) is None
    assert (event, HDS.hasLocation, assertion) not in graph
    assert placement(graph)[assertion] == {restricted()}
    assert "SyntheticClinic" not in graph.serialize(format="nt")

    ### The place name stays encrypted and in the restricted graph
    assert str(graph.value(place, THINX.interviewLocation)).startswith("enc:v1:")
    assert placement(graph)[place] == {restricted()}



def test_victim_type_on_trafficker_still_warns(
    generated_input, tmp_path
):
    graph = generate(generated_input, [CDM_ROW])["graph"]
    _, _, profile, _ = generated_input

    actor = next(graph.subjects(RDF.type, THINX.Trafficker))
    graph.add((actor, HDS.actorType, Literal("victim")))

    upload = assess(graph, profile, tmp_path, [])
    report = upload["validation_report"]

    assert report["can_upload"] is True
    assert report["counts"]["Warning"] == 1

    assert any(
        issue["property_uri"] == str(HDS.actorType)
        and issue["record"] == str(actor)
        and issue["value"] == "victim"
        for issue in report["issues"]
    )


def test_unknown_victim_group_type_still_warns(
    generated_input, tmp_path
):
    graph = generate(generated_input, [CDM_ROW])["graph"]
    _, _, profile, _ = generated_input

    group = next(graph.subjects(RDF.type, HDS.VictimGroup))
    graph.set((group, HDS.actorType, Literal("unknown-role")))

    upload = assess(graph, profile, tmp_path, [])
    report = upload["validation_report"]

    assert report["can_upload"] is True
    assert report["counts"]["Warning"] == 1

    assert any(
        issue["property_uri"] == str(HDS.actorType)
        and issue["record"] == str(group)
        for issue in report["issues"]
    )


def test_trafficker_cannot_bypass_vocabulary_with_group_type(
    generated_input, tmp_path
):
    graph = generate(generated_input, [CDM_ROW])["graph"]
    _, _, profile, _ = generated_input

    actor = next(graph.subjects(RDF.type, THINX.Trafficker))
    graph.add((actor, RDF.type, HDS.VictimGroup))
    graph.add((actor, HDS.actorType, Literal("victim")))

    upload = assess(graph, profile, tmp_path, [])
    report = upload["validation_report"]

    assert any(
        issue["property_uri"] == str(HDS.actorType)
        and issue["record"] == str(actor)
        and issue["value"] == "victim"
        for issue in report["issues"]
    )
