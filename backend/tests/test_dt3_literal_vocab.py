"""Additional literal vocabulary tests using dsip_team's reference JSON.

Property URIs are synthetic until thinx: namespace is approved.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dt3_vocabulary_shapes import build_literal_vocabulary_shapes
from dt3_shacl_validation import validate_rdf
from dt3_validation_report import build_researcher_report

VOCAB = (
    Path(__file__).resolve().parents[1]
    / "dt3_on_top_vocab_reference.json"
)

FIELDS = {
    "Date kind (thinx:dateKind values)": (
        "dateKind", ["event", "interview"]
    ),
    "Location level (thinx:locationLevel values)": (
        "locationLevel", ["country", "region", "city", "site"]
    ),
}

BASE = "https://example.org/dt3-test#"


class TestDT3LiteralVocabulary(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

        mappings = {
            scheme: BASE + field
            for scheme, (field, _) in FIELDS.items()
        }

        shapes = build_literal_vocabulary_shapes(
            VOCAB, mappings
        )

        self.shapes = self.folder / "shapes.ttl"
        shapes.serialize(
            destination=str(self.shapes), format="turtle"
        )

    def check_value(self, field, value):
        data = """
@prefix ex: <https://example.org/dt3-test#> .

ex:record1 ex:%s "%s" .
""" % (field, value)

        path = self.folder / "data.ttl"
        path.write_text(data, encoding="utf-8")

        result = validate_rdf(str(path), str(self.shapes))
        return build_researcher_report(result)

    def test_known_date_kinds(self):
        for value in ["event", "interview"]:
            with self.subTest(value=value):
                report = self.check_value("dateKind", value)
                self.assertEqual(report["status"], "passed")

    def test_unknown_date_kind_warning(self):
        report = self.check_value("dateKind", "unknown-kind")
        self.assertEqual(
            report["status"], "passed_with_warnings"
        )
        self.assertEqual(report["counts"]["Warning"], 1)
        self.assertEqual(
            report["issues"][0]["value"], "unknown-kind"
        )

    def test_known_location_levels(self):
        for value in ["country", "region", "city", "site"]:
            with self.subTest(value=value):
                report = self.check_value("locationLevel", value)
                self.assertEqual(report["status"], "passed")

    def test_unknown_location_level_warning(self):
        report = self.check_value(
            "locationLevel", "unknown-level"
        )
        self.assertEqual(
            report["status"], "passed_with_warnings"
        )
        self.assertEqual(report["counts"]["Warning"], 1)
        self.assertEqual(
            report["issues"][0]["field"], "locationLevel"
        )
        self.assertEqual(
            report["issues"][0]["value"], "unknown-level"
        )


if __name__ == "__main__":
    unittest.main()
