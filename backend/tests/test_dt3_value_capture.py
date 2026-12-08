"""D-T3 end-to-end SHACL value reporting test."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dt3_shacl_validation import validate_rdf
from dt3_validation_report import build_researcher_report


class TestDT3ValueCapture(unittest.TestCase):

    def test_unknown_value_in_researcher_report(self):
        shapes = """
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/test#> .

ex:EventShape a sh:NodeShape ;
    sh:targetClass ex:Event ;
    sh:property [
        sh:path ex:actorType ;
        sh:in ("role-a" "role-b") ;
        sh:severity sh:Warning ;
        sh:message "Researcher review required."
    ] .
"""

        data = """
@prefix ex: <https://example.org/test#> .

ex:event1 a ex:Event ;
    ex:actorType "unknown-role" .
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

        self.assertEqual(
            report["status"], "passed_with_warnings"
        )
        self.assertEqual(report["counts"]["Warning"], 1)
        self.assertEqual(len(report["issues"]), 1)

        issue = report["issues"][0]

        self.assertEqual(issue["field"], "actorType")
        self.assertEqual(issue["value"], "unknown-role")
        self.assertEqual(issue["severity"], "Warning")
        self.assertEqual(
            issue["record"],
            "https://example.org/test#event1"
        )
        self.assertEqual(
            issue["message"],
            "Researcher review required."
        )


if __name__ == "__main__":
    unittest.main()
