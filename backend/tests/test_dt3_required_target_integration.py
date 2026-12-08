"""Regression tests for required target and immutable upload.

All RDF is synthetic. No database or network access.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1]),
)

from rdflib import BNode, Graph, Literal, Namespace
from rdflib.namespace import RDF, SH

from dt3_required_target_guard import (
    check_required_targets,
    RequiredTargetCoverageError,
)
from dt3_immutable_upload import upload_validated_bytes
from dt3_preupload_flow import DT3UploadBlocked


EX = Namespace("https://example.org/dt3-test#")


def make_files(folder, data_class, shape_target):
    """Create synthetic RDF and SHACL files."""

    folder = Path(folder)
    data_file = folder / "data.ttl"
    shapes_file = folder / "shapes.ttl"

    data = Graph()

    if data_class is None:
        data.add((EX.other1, RDF.type, EX.OtherClass))
    else:
        data.add((EX.version1, RDF.type, data_class))
        data.add((
            EX.version1,
            EX.label,
            Literal("Synthetic version"),
        ))

    shapes = Graph()
    property_shape = BNode()

    shapes.add((EX.VersionShape, RDF.type, SH.NodeShape))
    shapes.add((
        EX.VersionShape,
        SH.targetClass,
        shape_target,
    ))
    shapes.add((
        EX.VersionShape,
        SH.property,
        property_shape,
    ))
    shapes.add((property_shape, SH.path, EX.label))
    shapes.add((
        property_shape,
        SH.minCount,
        Literal(1),
    ))

    data.serialize(
        destination=str(data_file),
        format="turtle",
    )
    shapes.serialize(
        destination=str(shapes_file),
        format="turtle",
    )

    return data_file, shapes_file


class TestRequiredTargets(unittest.TestCase):

    def check_guard(self, data_class, shape_target):
        with tempfile.TemporaryDirectory() as temp:
            data_file, shapes_file = make_files(
                temp,
                data_class,
                shape_target,
            )
            return check_required_targets(
                data_file,
                shapes_file,
                [str(EX.DatasetVersion)],
            )

    def test_valid_target_passes(self):
        result = self.check_guard(
            EX.DatasetVersion,
            EX.DatasetVersion,
        )
        self.assertTrue(result["required_targets_passed"])
        self.assertEqual(
            result["details"][0]["matched_focus_nodes"],
            1,
        )

    def test_missing_version_blocks(self):
        with self.assertRaises(
            RequiredTargetCoverageError
        ):
            self.check_guard(
                None,
                EX.DatasetVersion,
            )

    def test_missing_shacl_target_blocks(self):
        with self.assertRaises(
            RequiredTargetCoverageError
        ):
            self.check_guard(
                EX.DatasetVersion,
                EX.OtherClass,
            )

    def test_wrong_data_namespace_blocks(self):
        with self.assertRaises(
            RequiredTargetCoverageError
        ):
            self.check_guard(
                EX.OtherClass,
                EX.DatasetVersion,
            )

    def test_optional_actor_absent_passes(self):
        # Only DatasetVersion is mandatory.
        # No Actor is added to the synthetic data.
        result = self.check_guard(
            EX.DatasetVersion,
            EX.DatasetVersion,
        )
        self.assertTrue(result["required_targets_passed"])


class TestImmutableTargetIntegration(unittest.TestCase):

    def test_valid_snapshot_uploads_exact_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            data_file, shapes_file = make_files(
                temp,
                EX.DatasetVersion,
                EX.DatasetVersion,
            )

            original = data_file.read_bytes()
            received = []

            def mock_upload(content):
                received.append(content)
                return "MOCK_UPLOAD_COMPLETE"

            upload_validated_bytes(
                data_file,
                shapes_file,
                mock_upload,
                required_class_iris=[
                    str(EX.DatasetVersion)
                ],
            )

            self.assertEqual(received, [original])

    def assert_upload_blocked(
        self,
        data_class,
        shape_target,
    ):
        with tempfile.TemporaryDirectory() as temp:
            data_file, shapes_file = make_files(
                temp,
                data_class,
                shape_target,
            )

            received = []

            def mock_upload(content):
                received.append(content)

            with self.assertRaises(DT3UploadBlocked):
                upload_validated_bytes(
                    data_file,
                    shapes_file,
                    mock_upload,
                    required_class_iris=[
                        str(EX.DatasetVersion)
                    ],
                )

            self.assertEqual(received, [])

    def test_missing_version_never_uploads(self):
        self.assert_upload_blocked(
            None,
            EX.DatasetVersion,
        )

    def test_missing_shacl_target_never_uploads(self):
        self.assert_upload_blocked(
            EX.DatasetVersion,
            EX.OtherClass,
        )


if __name__ == "__main__":
    unittest.main()
