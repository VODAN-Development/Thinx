"""D-T3 controlled vocabulary warning tests.

All vocabulary values here are synthetic examples.
The final vocabulary must come from approved HDS/Thinx shapes.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dt3_shacl_validation import validate_rdf
from dt3_validation_report import build_researcher_report


SHAPES = """
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/test#> .

ex:EventShape a sh:NodeShape ;
    sh:targetClass ex:Event ;
    sh:property [
        sh:path ex:actorType ;
        sh:in ("synthetic-role-a" "synthetic-role-b") ;
        sh:severity sh:Warning ;
        sh:message
            "Actor type is outside the proposed vocabulary; researcher review required."
    ] .
"""


def make_data(value):
    return """
@prefix ex: <https://example.org/test#> .

ex:event1 a ex:Event ;
    ex:actorType "%s" .
""" % value


class TestDT3Vocabulary(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

        self.shapes = self.save("shapes.ttl", SHAPES)

    def save(self, name, content):
        path = self.folder / name
        path.write_text(content, encoding="utf-8")
        return str(path)

    def validate_value(self, value):
        data = self.save("data.ttl", make_data(value))
        return validate_rdf(data, self.shapes)

    def test_known_vocabulary_value_passes(self):
        result = self.validate_value("synthetic-role-a")

        self.assertTrue(result["conforms"], result)
        self.assertEqual(result["issues"], [])

    def test_unknown_value_generates_warning(self):
        result = self.validate_value("unknown-role")

        self.assertTrue(result["conforms"], result)
        self.assertEqual(len(result["issues"]), 1)

        issue = result["issues"][0]

        self.assertTrue(
            issue["severity"].endswith("#Warning")
        )
        self.assertEqual(
            issue["focus_node"],
            "https://example.org/test#event1"
        )
        self.assertEqual(
            issue["property"],
            "https://example.org/test#actorType"
        )

    def test_unknown_value_appears_in_researcher_report(self):
        result = self.validate_value("unknown-role")
        report = build_researcher_report(result)

        self.assertEqual(
            report["status"], "passed_with_warnings"
        )
        self.assertEqual(report["counts"]["Warning"], 1)
        self.assertEqual(
            report["issues"][0]["field"], "actorType"
        )
        self.assertIn(
            "researcher review",
            report["issues"][0]["message"]
        )


if __name__ == "__main__":
    unittest.main()
