"""D-T3 combined pre-upload flow tests.

Uses synthetic RDF and a mock uploader.
No network connections or AllegroGraph writes.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1])
)

from dt3_preupload_flow import (
    assess_rdf_before_upload,
    upload_after_assessment,
    DT3UploadBlocked,
)


SHAPES = """
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/dt3-test#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

ex:EventShape a sh:NodeShape ;
    sh:targetClass ex:Event ;
    sh:property [
        sh:path ex:code ;
        sh:minCount 1 ;
        sh:datatype xsd:string ;
        sh:severity sh:Violation
    ] ;
    sh:property [
        sh:path ex:category ;
        sh:in ("known") ;
        sh:severity sh:Warning
    ] .
"""

PREFIXES = """
@prefix ex: <https://example.org/dt3-test#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""


class TestDT3PreuploadFlow(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        folder = Path(self.temp.name)
        self.data = folder / "data.ttl"
        self.shapes = folder / "shapes.ttl"
        self.shapes.write_text(
            SHAPES, encoding="utf-8"
        )

        self.uploads = []

    def set_data(self, rdf):
        self.data.write_text(
            PREFIXES + rdf, encoding="utf-8"
        )

    def mock_upload(self, rdf_bytes):
        self.assertIsInstance(rdf_bytes, bytes)
        self.uploads.append(rdf_bytes)
        return "MOCK_UPLOAD_SUCCESS"

    def upload(self):
        return upload_after_assessment(
            str(self.data),
            str(self.shapes),
            self.mock_upload,
            required_class_iris=[
                "https://example.org/dt3-test#Event"
            ],
        )

    def test_valid_rdf_allows_mock_upload(self):
        self.set_data("""
ex:event1 a ex:Event ;
    ex:code "R001" ;
    ex:category "known" .
""")

        result = self.upload()

        self.assertEqual(
            result["validation_report"]["status"],
            "passed",
        )
        self.assertEqual(
            result["validation_report"]["target_coverage"][
                "evaluated_shapes"
            ],
            1,
        )
        self.assertEqual(len(self.uploads), 1)
        self.assertEqual(
            self.uploads,
            [self.data.read_bytes()],
        )

    def test_warning_is_reported(self):
        self.set_data("""
ex:event1 a ex:Event ;
    ex:code "R001" ;
    ex:category "unknown" .
""")

        result = self.upload()
        report = result["validation_report"]

        self.assertEqual(
            report["status"], "passed_with_warnings"
        )
        self.assertGreaterEqual(
            report["counts"]["Warning"], 1
        )
        self.assertEqual(len(self.uploads), 1)

    def test_violation_blocks_upload(self):
        self.set_data("""
ex:event1 a ex:Event ;
    ex:code "123"^^xsd:integer .
""")

        with self.assertRaises(
            DT3UploadBlocked
        ) as context:
            self.upload()

        self.assertEqual(
            context.exception.report["status"],
            "blocked",
        )
        self.assertEqual(self.uploads, [])

    def test_malformed_rdf_blocks_upload(self):
        self.data.write_text(
            "not valid Turtle {{{",
            encoding="utf-8",
        )

        with self.assertRaises(
            DT3UploadBlocked
        ) as context:
            self.upload()

        self.assertEqual(
            context.exception.report["status"],
            "blocked",
        )
        self.assertTrue(
            context.exception.report["technical_error"]
        )
        self.assertEqual(self.uploads, [])

    def test_legacy_without_required_class_cannot_upload(self):
        self.set_data("""
ex:event1 a ex:Event ;
    ex:code "R001" .
""")

        with self.assertRaises(TypeError):
            upload_after_assessment(
                str(self.data),
                str(self.shapes),
                self.mock_upload,
            )

        self.assertEqual(self.uploads, [])

    def test_legacy_missing_target_blocks_upload(self):
        self.set_data("""
ex:record1 a ex:OtherClass ;
    ex:code "R001" .
""")

        with self.assertRaises(DT3UploadBlocked):
            self.upload()

        self.assertEqual(self.uploads, [])

    def test_unmatched_target_is_reported(self):
        self.set_data("""
ex:record1 a ex:OtherClass ;
    ex:code "R001" .
""")

        report = assess_rdf_before_upload(
            str(self.data), str(self.shapes)
        )

        self.assertEqual(
            report["target_coverage"][
                "not_evaluated_shapes"
            ],
            1,
        )
        self.assertEqual(
            report["target_coverage"][
                "evaluated_shapes"
            ],
            0,
        )


if __name__ == "__main__":
    unittest.main()
