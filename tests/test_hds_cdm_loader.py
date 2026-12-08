"""Regression tests for fail-closed HDS CDM loading."""

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from hds_cdm_loader import load_hds_cdm, DEFAULT_BUNDLE


class HDSCDMLoaderTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.bundle = Path(self.temp.name) / "hds"
        shutil.copytree(DEFAULT_BUNDLE, self.bundle)

    def read_manifest(self):
        return json.loads(
            (self.bundle / "manifest.json").read_text(
                encoding="utf-8"
            )
        )

    def write_manifest(self, manifest):
        (self.bundle / "manifest.json").write_text(
            json.dumps(manifest, indent=2),
            encoding="utf-8",
        )

    def replace_and_rehash(self, filename, content):
        path = self.bundle / filename
        path.write_bytes(content)

        manifest = self.read_manifest()

        manifest["files"][filename] = (
            hashlib.sha256(content).hexdigest()
        )

        self.write_manifest(manifest)

    def test_valid_bundle(self):
        model = load_hds_cdm(self.bundle)

        self.assertGreater(len(model.ontology), 0)
        self.assertGreater(len(model.shapes), 0)

        self.assertEqual(
            model.source_commit,
            self.read_manifest()["source_commit"],
        )

    def test_missing_manifest(self):
        (self.bundle / "manifest.json").unlink()

        with self.assertRaises(RuntimeError):
            load_hds_cdm(self.bundle)

    def test_invalid_manifest_json(self):
        (self.bundle / "manifest.json").write_text(
            "{invalid json",
            encoding="utf-8",
        )

        with self.assertRaises(RuntimeError):
            load_hds_cdm(self.bundle)

    def test_unexpected_source_repository(self):
        manifest = self.read_manifest()

        manifest["source_repository"] = (
            "https://example.org/untrusted"
        )

        self.write_manifest(manifest)

        with self.assertRaisesRegex(
            RuntimeError, "Unexpected source repository"
        ):
            load_hds_cdm(self.bundle)

    def test_missing_ontology_file(self):
        (self.bundle / "hds-cdm.ttl").unlink()

        with self.assertRaises(RuntimeError):
            load_hds_cdm(self.bundle)

    def test_ontology_hash_mismatch(self):
        path = self.bundle / "hds-cdm.ttl"

        path.write_bytes(
            path.read_bytes() + b"\n# unexpected change\n"
        )

        with self.assertRaisesRegex(
            RuntimeError, "SHA256 mismatch"
        ):
            load_hds_cdm(self.bundle)

    def test_invalid_ontology_turtle_with_valid_hash(self):
        self.replace_and_rehash(
            "hds-cdm.ttl",
            b"this is not valid Turtle !!!",
        )

        with self.assertRaises(RuntimeError):
            load_hds_cdm(self.bundle)

    def test_invalid_shapes_turtle_with_valid_hash(self):
        self.replace_and_rehash(
            "hds-cdm-shapes.ttl",
            b"this is not valid Turtle !!!",
        )

        with self.assertRaises(RuntimeError):
            load_hds_cdm(self.bundle)

    def test_empty_ontology_with_valid_hash(self):
        self.replace_and_rehash(
            "hds-cdm.ttl",
            b"",
        )

        with self.assertRaisesRegex(
            RuntimeError, "Empty ontology or shapes graph"
        ):
            load_hds_cdm(self.bundle)

    def test_invalid_shacl_constraint_with_valid_hash(self):
        path = self.bundle / "hds-cdm-shapes.ttl"

        invalid_shape = b"""
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/> .

ex:InvalidShape a sh:NodeShape ;
    sh:targetNode ex:item ;
    sh:property [
        sh:path ex:value ;
        sh:minCount "not-an-integer"
    ] .
"""

        self.replace_and_rehash(
            "hds-cdm-shapes.ttl",
            path.read_bytes() + b"\n" + invalid_shape,
        )

        with self.assertRaises(RuntimeError):
            load_hds_cdm(self.bundle)

    def test_semantically_invalid_ontology_with_valid_hash(self):
        self.replace_and_rehash(
            "hds-cdm.ttl",
            b"""
@prefix ex: <https://example.org/> .
ex:item ex:label "Valid syntax but missing HDS vocabulary" .
""",
        )

        with self.assertRaisesRegex(
            RuntimeError, "HDS reference validation failed"
        ):
            load_hds_cdm(self.bundle)


if __name__ == "__main__":
    unittest.main()