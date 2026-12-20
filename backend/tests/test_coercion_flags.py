# Yes/no coercion flag columns: schema targets, one-to-one mapping and RDF output. Synthetic values only.

from rdflib import URIRef
from rdflib.namespace import RDF

from test_ali_etl_optional_fields import FULL_ROW, generate, only_incident
from test_thinx_semantic_profile import (  # noqa: F401  (pytest fixtures)
    assess,
    generated_input,
    semantic_profile,
    valid_graph,
)
from thinx_semantic_profile import HDS


FLAG_ROW = dict(
    FULL_ROW,
    **{
        "Attribute.beating": "Yes",
        "Attribute.detention": " yes ",
        "Attribute.torture": "No",
        "Attribute.killing": None,
    },
)


def characteristics(graph):
    return set(graph.objects(only_incident(graph), HDS.incidentCharacteristic))


def test_flag_targets_are_offered_and_supported():
    from dt2_mapping_contract import schema_for_ai
    from dt2_schema_draft import COERCION_FLAG_FIELDS
    from thinx_rdf_generator import SUPPORTED_TARGETS

    offered = {
        f"Attribute.{f['name']}" for f in schema_for_ai()["Attribute"]["fields"]
    }
    for field in COERCION_FLAG_FIELDS:
        assert f"Attribute.{field}" in offered
        assert f"Attribute.{field}" in SUPPORTED_TARGETS


def test_flag_labels_exist_in_the_pinned_cdm(semantic_profile):
    from dt2_schema_draft import COERCION_FLAG_FIELDS
    from thinx_rdf_generator import cdm_allowed_values

    bundle = semantic_profile[0]
    allowed = cdm_allowed_values(bundle.shapes, HDS.characteristic)
    assert set(COERCION_FLAG_FIELDS.values()) <= allowed


def test_abuse_and_captivity_become_cdm_characteristic_nodes(generated_input, tmp_path):
    row = dict(
        FULL_ROW,
        **{
            "Attribute.starvation": "Yes",
            "Attribute.forced_labour": "Yes",
            "Attribute.tying": "yes",
        },
    )
    result = generate(generated_input, [row])
    graph = result["graph"]
    nodes = characteristics(graph)

    assert {str(graph.value(n, HDS.characteristic)) for n in nodes} == {"Abuse", "Captivity"}
    assert all((n, RDF.type, HDS.IncidentCharacteristic) in graph for n in nodes)

    _, _, profile, _ = generated_input
    upload = assess(graph, profile, tmp_path, [])
    assert upload["validation_report"]["can_upload"] is True


def test_several_flag_columns_map_side_by_side():
    from dt2_mandatory_mapping import merge_ai_mapping

    plan = {"fixed_mapping": {}, "remaining_columns": ["Beating", "Torture", "Shooting"]}
    merged = merge_ai_mapping(
        plan,
        {"Beating": "Attribute.beating", "Torture": "Attribute.torture", "Shooting": None},
    )
    assert merged == {
        "Beating": "Attribute.beating",
        "Torture": "Attribute.torture",
        "Shooting": None,
    }


def test_yes_flags_become_cdm_characteristics(generated_input, tmp_path):
    result = generate(generated_input, [FLAG_ROW])
    _, _, profile, _ = generated_input

    assert characteristics(result["graph"]) == {
        HDS.coercionBeating,
        HDS.coercionDetention,
    }
    assert result["warnings"] == []

    upload = assess(result["graph"], profile, tmp_path, [])
    assert upload["validation_report"]["can_upload"] is True


def test_excel_booleans_and_numbers_are_read_as_flags(generated_input):
    row = dict(
        FULL_ROW,
        **{
            "Attribute.beating": True,
            "Attribute.torture": 1,
            "Attribute.detention": False,
            "Attribute.killing": 0,
        },
    )
    graph = generate(generated_input, [row])["graph"]
    assert characteristics(graph) == {HDS.coercionBeating, HDS.coercionTorture}


def test_other_answers_warn_without_echoing_the_cell(generated_input):
    row = dict(FULL_ROW, **{"Attribute.beating": "SyntheticFreeText"})
    result = generate(generated_input, [row])

    assert characteristics(result["graph"]) == set()
    assert [w["concept"] for w in result["warnings"]] == ["incident_characteristic"]
    assert "SyntheticFreeText" not in str(result["warnings"])


def test_flags_and_type_column_add_up(generated_input):
    row = dict(FLAG_ROW, **{"Attribute.type": "Torture"})
    graph = generate(generated_input, [row])["graph"]

    assert characteristics(graph) == {
        HDS.coercionBeating,
        HDS.coercionDetention,
        HDS.coercionTorture,
    }
    assert all(isinstance(c, URIRef) for c in characteristics(graph))
