"""Unmapped source columns kept as encrypted key-value nodes. Synthetic values only."""

from datetime import datetime

from openpyxl import Workbook
from rdflib.namespace import RDF

from data_protection import decrypt_value
from test_ali_etl_optional_fields import FULL_ROW, generate, only_incident
from test_dt2_mapping_api import applied_record_id, workflow  # noqa: F401  (pytest fixture)
from test_security import backend  # noqa: F401  (pytest fixture)
from test_thinx_semantic_profile import (  # noqa: F401  (pytest fixtures)
    VERSION,
    assess,
    generated_input,
    semantic_profile,
    valid_graph,
)
from thinx_semantic_profile import THINX


EXTRA_ROW = dict(FULL_ROW, **{
    "extra:Synthetic note": "Made-up remark 42",
    "extra:Seen on": datetime(2024, 5, 1, 9, 30),
    "extra:Empty column": "  ",
})


def extra_fields(graph):
    ### Heading -> decrypted value of every extra field node
    return {
        str(graph.value(node, THINX.sourceColumn)): decrypt_value(str(graph.value(node, THINX.rawValue)))
        for node in graph.subjects(RDF.type, THINX.ExtraField)
    }


def test_filled_extra_cells_become_nodes_on_the_incident(generated_input):
    graph = generate(generated_input, [EXTRA_ROW])["graph"]
    event = only_incident(graph)

    nodes = set(graph.subjects(RDF.type, THINX.ExtraField))
    assert set(graph.objects(event, THINX.extraField)) == nodes
    assert extra_fields(graph) == {
        "Synthetic note": "Made-up remark 42",
        "Seen on": "2024-05-01T09:30:00",
    }


def test_extra_values_are_encrypted(generated_input):
    graph = generate(generated_input, [EXTRA_ROW])["graph"]

    values = [str(v) for v in graph.objects(None, THINX.rawValue)]
    assert len(values) == 2
    assert all(v.startswith("enc:v1:") for v in values)
    assert "Made-up remark 42" not in graph.serialize(format="nt")


def test_kept_columns_are_reported_once(generated_input):
    rows = [EXTRA_ROW, dict(EXTRA_ROW, **{"extra:Synthetic note": None})]
    warnings = generate(generated_input, rows)["warnings"]

    assert warnings == [{
        "row": "all",
        "concept": "extra_columns",
        "message": "2 source column(s) outside the structure kept as encrypted extra fields: Seen on, Synthetic note.",
    }]


def test_values_restricted_and_headings_public(generated_input):
    from thinx_named_graph_pipeline import load_classification, prepare_named_graphs

    graph = generate(generated_input, [EXTRA_ROW])["graph"]
    restricted = load_classification().restricted_graph(VERSION)

    graph_of = {}
    for _, p, _, c in prepare_named_graphs(graph, str(VERSION)).quads((None, None, None, None)):
        graph_of.setdefault(p, set()).add(getattr(c, "identifier", c))

    assert graph_of[THINX.rawValue] == {restricted}
    assert graph_of[THINX.sourceColumn] == {VERSION}
    assert graph_of[THINX.extraField] == {VERSION}


def test_row_with_extras_passes_combined_gate(generated_input, tmp_path):
    graph = generate(generated_input, [EXTRA_ROW])["graph"]
    _, _, profile, _ = generated_input

    calls = []
    upload = assess(graph, profile, tmp_path, calls)

    assert upload["validation_report"]["can_upload"] is True
    assert len(calls) == 1


def test_headings_that_differ_only_in_case_stay_apart(generated_input):
    row = dict(FULL_ROW, **{"extra:Notes": "first", "extra:notes": "second"})
    graph = generate(generated_input, [row])["graph"]

    assert extra_fields(graph) == {"Notes": "first", "notes": "second"}


def test_unmapped_column_reaches_the_rdf_step(workflow):
    from dt2_pipeline_input import load_approved_pipeline_input

    w = workflow

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(w["payload"]["columns"] + ["synthetic remark"])
    sheet.append(["2024", "MockTown", "MockAlias", "P001", 500, "Made-up remark"])
    workbook.save(w["path"])
    w["payload"]["columns"] = w["payload"]["columns"] + ["synthetic remark"]

    result = load_approved_pipeline_input(
        w["workspace"], applied_record_id(w), w["researcher_id"]
    )

    assert result["rows"] == [{
        "TraffickingEvent.date": "2024",
        "Location.name": "MockTown",
        "Agent.alias": "MockAlias",
        "Interviewee.id": "P001",
        "Ransom.amount": 500,
        "extra:synthetic remark": "Made-up remark",
    }]
