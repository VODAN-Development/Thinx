"""D-T3 immutable upload tests using synthetic RDF only."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import dt3_immutable_upload as immutable
from dt3_preupload_flow import DT3UploadBlocked


SHAPES = """
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/dt3-test#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

ex:RecordShape a sh:NodeShape ;
    sh:targetClass ex:Record ;
    sh:property [
        sh:path ex:code ;
        sh:minCount 1 ;
        sh:datatype xsd:string ;
        sh:severity sh:Violation
    ] .
"""

PREFIX = """
@prefix ex: <https://example.org/dt3-test#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""

VALID = (PREFIX + """
ex:record1 a ex:Record ;
    ex:code "R001" .
""").encode("utf-8")

INVALID = (PREFIX + """
ex:record1 a ex:Record ;
    ex:code "123"^^xsd:integer .
""").encode("utf-8")


class TestDT3ImmutableUpload(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        folder = Path(self.temp.name)
        self.data = folder / "data.ttl"
        self.shapes = folder / "shapes.ttl"
        self.shapes.write_text(SHAPES, encoding="utf-8")

        self.uploads = []

    def mock_upload(self, rdf_bytes):
        self.assertIsInstance(rdf_bytes, bytes)
        self.uploads.append(rdf_bytes)
        return "MOCK_SUCCESS"

    def upload(self):
        return immutable.upload_validated_bytes(
            str(self.data),
            str(self.shapes),
            self.mock_upload,
            required_class_iris=[
                "https://example.org/dt3-test#Record"
            ],
        )

    def test_required_class_argument_cannot_be_omitted(self):
        self.data.write_bytes(VALID)

        with self.assertRaises(TypeError):
            immutable.upload_validated_bytes(
                str(self.data),
                str(self.shapes),
                self.mock_upload,
            )

        self.assertEqual(self.uploads, [])

    def test_validated_bytes_are_uploaded(self):
        self.data.write_bytes(VALID)

        result = self.upload()

        self.assertEqual(
            result["validation_report"]["status"], "passed"
        )
        self.assertEqual(self.uploads, [VALID])

    def test_source_mutation_does_not_change_uploaded_bytes(self):
        self.data.write_bytes(VALID)
        original = immutable.assess_rdf_before_upload

        def assess_then_mutate(snapshot, shapes):
            result = original(snapshot, shapes)
            self.data.write_bytes(INVALID)
            return result

        with patch.object(
            immutable,
            "assess_rdf_before_upload",
            side_effect=assess_then_mutate,
        ):
            self.upload()

        self.assertEqual(self.data.read_bytes(), INVALID)
        self.assertEqual(self.uploads, [VALID])

    def test_violation_blocks_upload(self):
        self.data.write_bytes(INVALID)

        with self.assertRaises(DT3UploadBlocked):
            self.upload()

        self.assertEqual(self.uploads, [])

    def test_malformed_rdf_blocks_upload(self):
        self.data.write_bytes(b"invalid turtle {{{")

        with self.assertRaises(DT3UploadBlocked):
            self.upload()

        self.assertEqual(self.uploads, [])

    def test_missing_file_blocks_upload(self):
        with self.assertRaises(DT3UploadBlocked):
            self.upload()

        self.assertEqual(self.uploads, [])


if __name__ == "__main__":
    unittest.main()
