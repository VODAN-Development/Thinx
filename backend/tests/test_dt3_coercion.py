"""D-T3 coercion validation using dsip_team's vocabulary.

Preserves experienced and witnessed coercion separately.
All RDF records and namespaces are synthetic.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rdflib import Graph

from dt3_iri_vocabulary_shapes import build_iri_vocabulary_shapes
from dt3_shacl_validation import validate_rdf
from dt3_validation_report import build_researcher_report


VOCAB = (
    Path(__file__).resolve().parents[1]
    / "dt3_on_top_vocab_reference.json"
)

SCHEME = "Coercion type (thinx)"

ONTOLOGY = "https://example.org/dt3-ontology#"
CONCEPTS = "https://example.org/dt3-coercion#"


class TestDT3Coercion(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

        shapes = Graph()

        for property_name in (
            "coercionExperienced",
            "coercionWitnessed",
        ):
            generated = build_iri_vocabulary_shapes(
                VOCAB,
                SCHEME,
                ONTOLOGY + property_name,
                CONCEPTS,
            )
            shapes += generated

        self.shapes = self.folder / "shapes.ttl"
        shapes.serialize(
            destination=str(self.shapes),
            format="turtle",
        )

    def check(self, properties):
        data = """
@prefix ex: <https://example.org/dt3-ontology#> .
@prefix concept: <https://example.org/dt3-coercion#> .

<urn:synthetic:event:1> a ex:TraffickingEvent ;
    %s
    ex:testMarker "synthetic" .
""" % properties

        path = self.folder / "data.ttl"
        path.write_text(data, encoding="utf-8")

        result = validate_rdf(
            str(path), str(self.shapes)
        )

        return build_researcher_report(result)

    def test_known_experienced_coercion(self):
        report = self.check(
            "ex:coercionExperienced concept:detention ;"
        )
        self.assertEqual(report["status"], "passed")

    def test_known_witnessed_coercion(self):
        report = self.check(
            "ex:coercionWitnessed concept:beating ;"
        )
        self.assertEqual(report["status"], "passed")

    def test_both_relationships_are_preserved(self):
        report = self.check(
            "ex:coercionExperienced concept:torture ;"
            "ex:coercionWitnessed concept:detention ;"
        )
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["issues"], [])

    def test_unknown_witnessed_value_warns(self):
        report = self.check(
            "ex:coercionWitnessed concept:unknownType ;"
        )
        self.assertEqual(
            report["status"], "passed_with_warnings"
        )
        self.assertEqual(report["counts"]["Warning"], 1)
        self.assertEqual(
            report["issues"][0]["field"],
            "coercionWitnessed"
        )

    def test_literal_instead_of_iri_blocks(self):
        report = self.check(
            'ex:coercionExperienced "detention" ;'
        )
        self.assertEqual(report["status"], "blocked")
        self.assertGreaterEqual(
            report["counts"]["Violation"], 1
        )
        self.assertFalse(report["can_upload"])

    def test_coercion_is_not_mandatory(self):
        report = self.check("")
        self.assertEqual(report["status"], "passed")


if __name__ == "__main__":
    unittest.main()
