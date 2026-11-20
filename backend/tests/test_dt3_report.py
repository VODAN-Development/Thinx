"""D-T3 researcher-readable report tests."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dt3_shacl_validation import validate_rdf
from dt3_validation_report import build_researcher_report

SH = "http://www.w3.org/ns/shacl#"


class TestDT3Report(unittest.TestCase):

    def test_valid_report(self):
        result = {
            "conforms": True,
            "issues": [],
            "error": None,
        }
        report = build_researcher_report(result)

        self.assertEqual(report["status"], "passed")
        self.assertTrue(report["can_upload"])
        self.assertEqual(report["counts"]["Violation"], 0)

    def test_warning_report(self):
        result = {
            "conforms": True,
            "issues": [{
                "severity": SH + "Warning",
                "focus_node": "urn:event:1",
                "property": "http://example.org/hds#actorType",
                "message": "Researcher review required.",
            }],
            "error": None,
        }
        report = build_researcher_report(result)

        self.assertEqual(
            report["status"], "passed_with_warnings"
        )
        self.assertTrue(report["can_upload"])
        self.assertEqual(report["counts"]["Warning"], 1)
        self.assertEqual(report["issues"][0]["field"], "actorType")
        self.assertEqual(report["issues"][0]["record"], "urn:event:1")

    def test_violation_report(self):
        result = {
            "conforms": False,
            "issues": [{
                "severity": SH + "Violation",
                "focus_node": "urn:event:2",
                "property": "http://schema.org/location",
                "message": "Invalid location.",
            }],
            "error": None,
        }
        report = build_researcher_report(result)

        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["can_upload"])
        self.assertEqual(report["counts"]["Violation"], 1)
        self.assertEqual(report["issues"][0]["field"], "location")

    def test_technical_error_blocks_upload(self):
        result = {
            "conforms": False,
            "issues": [],
            "error": "No SHACL shapes found.",
        }
        report = build_researcher_report(result)

        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["can_upload"])
        self.assertIsNotNone(report["technical_error"])

    def test_real_shacl_result_becomes_readable_report(self):
        shapes = """
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/test#> .

ex:EventShape a sh:NodeShape ;
    sh:targetClass ex:Event ;
    sh:property [
        sh:path ex:actor ;
        sh:class ex:Agent ;
        sh:message "Actor must be an Agent."
    ] .
"""
        data = """
@prefix ex: <https://example.org/test#> .

ex:event1 a ex:Event ;
    ex:actor ex:actor1 .

ex:actor1 a ex:OtherClass .
"""

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            data_path = folder / "data.ttl"
            shapes_path = folder / "shapes.ttl"

            data_path.write_text(data, encoding="utf-8")
            shapes_path.write_text(shapes, encoding="utf-8")

            validation = validate_rdf(
                str(data_path), str(shapes_path)
            )
            report = build_researcher_report(validation)

        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["can_upload"])
        self.assertEqual(report["counts"]["Violation"], 1)
        self.assertEqual(report["issues"][0]["field"], "actor")
        self.assertEqual(
            report["issues"][0]["record"],
            "https://example.org/test#event1"
        )
        self.assertEqual(
            report["issues"][0]["message"],
            "Actor must be an Agent."
        )


if __name__ == "__main__":
    unittest.main()
