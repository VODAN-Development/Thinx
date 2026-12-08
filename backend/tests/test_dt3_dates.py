"""D-T3 date datatype tests.

Provisional SHACL profile:
- xsd:gYear, xsd:date and xsd:dateTime are supported.
- Event dates are not mandatory yet.
- No real RDF data or AllegroGraph connection.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dt3_shacl_validation import validate_rdf
from dt3_preupload_gate import (
    validate_then_upload,
    SHACLUploadBlocked,
)
from dt3_validation_report import build_researcher_report


SHAPES = """
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/test#> .
@prefix schema: <http://schema.org/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

ex:EventShape a sh:NodeShape ;
    sh:targetClass ex:TraffickingEvent ;
    sh:property [
        sh:path schema:startDate ;
        sh:or (
            [ sh:datatype xsd:date ]
            [ sh:datatype xsd:dateTime ]
            [ sh:datatype xsd:gYear ]
        ) ;
        sh:message "Start date must use xsd:gYear, xsd:date or xsd:dateTime."
    ] ;
    sh:property [
        sh:path schema:endDate ;
        sh:or (
            [ sh:datatype xsd:date ]
            [ sh:datatype xsd:dateTime ]
            [ sh:datatype xsd:gYear ]
        ) ;
        sh:message "End date must use xsd:gYear, xsd:date or xsd:dateTime."
    ] .
"""


def event_rdf(properties=""):
    return """
@prefix ex: <https://example.org/test#> .
@prefix schema: <http://schema.org/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

ex:event1 a ex:TraffickingEvent ;
    %s
    ex:testMarker "synthetic" .
""" % properties


class TestDT3Dates(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.shapes = self.save("shapes.ttl", SHAPES)

    def save(self, name, content):
        path = self.folder / name
        path.write_text(content, encoding="utf-8")
        return str(path)

    def validate_event(self, properties):
        data = self.save("event.ttl", event_rdf(properties))
        return validate_rdf(data, self.shapes)

    def test_date_only_accepted(self):
        result = self.validate_event(
            'schema:startDate "2026-11-20"^^xsd:date ;'
        )
        self.assertTrue(result["conforms"], result)

    def test_datetime_accepted(self):
        result = self.validate_event(
            'schema:startDate "2026-11-20T14:30:00"^^xsd:dateTime ;'
        )
        self.assertTrue(result["conforms"], result)

    def test_mixed_start_and_end_dates_accepted(self):
        result = self.validate_event(
            'schema:startDate "2026-11-20"^^xsd:date ;'
            'schema:endDate "2026-11-21T12:00:00"^^xsd:dateTime ;'
        )
        self.assertTrue(result["conforms"], result)

    def test_year_only_start_accepted(self):
        result = self.validate_event(
            'schema:startDate "2024"^^xsd:gYear ;'
        )
        self.assertTrue(result["conforms"], result)

    def test_year_only_end_accepted(self):
        result = self.validate_event(
            'schema:endDate "2025"^^xsd:gYear ;'
        )
        self.assertTrue(result["conforms"], result)

    def test_year_and_date_combination_accepted(self):
        result = self.validate_event(
            'schema:startDate "2024"^^xsd:gYear ;'
            'schema:endDate "2025-06-15"^^xsd:date ;'
        )
        self.assertTrue(result["conforms"], result)

    def test_plain_string_year_rejected(self):
        result = self.validate_event(
            'schema:startDate "2024"^^xsd:string ;'
        )
        self.assertFalse(result["conforms"], result)

    def test_missing_date_not_mandatory(self):
        result = self.validate_event("")
        self.assertTrue(result["conforms"], result)

    def test_string_date_rejected(self):
        result = self.validate_event(
            'schema:startDate "2026-11-20"^^xsd:string ;'
        )
        self.assertFalse(result["conforms"], result)
        self.assertGreaterEqual(len(result["issues"]), 1)

    def test_invalid_end_date_report_and_upload_block(self):
        data = self.save(
            "wrong_end_date.ttl",
            event_rdf('schema:endDate "2026"^^xsd:integer ;')
        )

        result = validate_rdf(data, self.shapes)
        report = build_researcher_report(result)

        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["can_upload"])
        self.assertTrue(any(
            issue["field"] == "endDate"
            for issue in report["issues"]
        ))

        calls = []

        def mock_upload(path):
            calls.append(path)
            return "UPLOADED"

        with self.assertRaises(SHACLUploadBlocked):
            validate_then_upload(
                data, self.shapes, mock_upload
            )

        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
