"""Tests for the DPV sensitivity marking (backend/sensitivity.py, ontology/thinx-sensitivity*.ttl).

Run from the backend folder:
    python -m pytest tests/test_sensitivity.py -v
"""
import sys
from pathlib import Path

import pytest
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import FOAF, RDF

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sensitivity import Classification, DPV, THINX  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PD = Namespace('https://w3id.org/dpv/pd#')
SCHEMA = Namespace('http://schema.org/')
EX = Namespace('https://thinx.example/dataset/batch-03/v1/')
VERSION = URIRef(str(EX))
TOKEN = Literal('enc:v1:gAAAAABexample')


@pytest.fixture(scope='module')
def rules():
    return Classification.load()


def sample(name=TOKEN):
    g = Graph()
    g.add((EX['case/C-1'], SCHEMA.location, EX['place/kassala']))
    g.add((EX['case/C-1'], SCHEMA.startDate, Literal('2025-03')))
    g.add((EX['actor/a1'], FOAF.name, name))
    g.add((EX['actor/a1'], THINX.alias, TOKEN))
    g.add((EX['case/C-1'], THINX.coercion, THINX.torture))
    return g


def test_classification_file_parses_and_marks_the_trafficker_fields(rules):
    assert rules.is_highly_sensitive(FOAF.name)
    assert rules.is_highly_sensitive(THINX.alias)
    assert rules.is_highly_sensitive(THINX.coercion)
    assert not rules.is_highly_sensitive(SCHEMA.startDate)
    assert PD.Name in rules.categories[FOAF.name]


def test_every_raw_twin_has_the_level_of_its_class(rules):
    for twin, source in rules.graph.subject_objects(THINX.rawTwinOf):
        assert rules.level[twin] == rules.level[source], twin


def test_only_dpv_and_thinx_levels_are_used(rules):
    levels = set(rules.level.values())
    assert levels <= {THINX.NotPersonal, THINX.Personal, THINX.HighlySensitive}


def test_split_puts_highly_sensitive_triples_in_the_restricted_graph(rules):
    quads = rules.split(sample(), VERSION)
    restricted = Classification.restricted_graph(VERSION)
    assert restricted == URIRef(str(VERSION) + 'restricted')
    by_pred = {p: g for s, p, o, g in quads}
    assert by_pred[FOAF.name] == restricted
    assert by_pred[THINX.coercion] == restricted
    assert by_pred[SCHEMA.location] == VERSION
    assert by_pred[SCHEMA.startDate] == VERSION


def test_restricted_graph_without_trailing_slash():
    assert Classification.restricted_graph('https://x.org/v1') == URIRef('https://x.org/v1/restricted')


def test_restricted_graph_is_described_with_dpv_in_the_version_graph(rules):
    quads = rules.describe_restricted(VERSION)
    restricted = Classification.restricted_graph(VERSION)
    assert all(g == VERSION and s == restricted for s, p, o, g in quads)
    triples = {(p, o) for s, p, o, g in quads}
    assert (RDF.type, THINX.RestrictedGraph) in triples
    assert (THINX.sensitivityLevel, THINX.HighlySensitive) in triples
    assert (DPV.hasPersonalData, PD.Name) in triples
    assert (DPV.hasTechnicalMeasure, DPV.Encryption) in triples


def test_check_protection_finds_a_plain_name_without_showing_it(rules):
    assert rules.check_protection(sample()) == []
    problems = rules.check_protection(sample(name=Literal('Plain Name')))
    assert len(problems) == 1 and problems[0]['property'] == str(FOAF.name)
    assert 'Plain Name' not in str(problems)


def _shacl(data):
    pyshacl = pytest.importorskip('pyshacl')
    shapes = Graph().parse(ROOT / 'ontology' / 'thinx-sensitivity-shapes.ttl')
    conforms, _, text = pyshacl.validate(data, shacl_graph=shapes, allow_warnings=True)
    return conforms, text


def test_shacl_rejects_a_plain_text_trafficker_name():
    assert _shacl(sample())[0]
    conforms, text = _shacl(sample(name=Literal('Plain Name')))
    assert not conforms and 'encrypted' in text


def test_shacl_accepts_the_generated_restricted_graph_description(rules):
    g = Graph()
    for s, p, o, _ in rules.describe_restricted(VERSION):
        g.add((s, p, o))
    assert _shacl(g)[0]
