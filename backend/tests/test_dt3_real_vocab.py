"""D-T3 tests using dsip_team's On-Top vocabulary reference.

Vocabulary source: dt3_on_top_vocab_reference.json
RDF records are synthetic. No AllegroGraph connection.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dt3_vocabulary_shapes import build_literal_vocabulary_shapes
from dt3_shacl_validation import validate_rdf
from dt3_validation_report import build_researcher_report


VOCAB_FILE = (
    Path(__file__).resolve().parents[1]
    / "dt3_on_top_vocab_reference.json"
)

SCHEME = "Actor type (hds:actorType values)"

PROPERTY = (
    "https://vodan-development.github.io/"
    "HDS-Centralized-Common-Data-Model/"
    "hds-cdm.ttl#actorType"
)


class TestDT3RealVocabulary(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

        shapes = build_literal_vocabulary_shapes(
            VOCAB_FILE, {SCHEME: PROPERTY}
        )

        self.shapes_path = self.folder / "shapes.ttl"
        shapes.serialize(
            destination=str(self.shapes_path),
            format="turtle"
        )

    def validate_actor(self, value):
        data = """
@prefix hds: <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#> .

<urn:synthetic:actor:1>
    hds:actorType "%s" .
""" % value

        data_path = self.folder / "data.ttl"
        data_path.write_text(data, encoding="utf-8")

        return validate_rdf(
            str(data_path), str(self.shapes_path)
        )

    def test_actor_vocabulary_loaded(self):
        with VOCAB_FILE.open(encoding="utf-8-sig") as f:
            document = json.load(f)

        values = [
            entry["code"]
            for entry in document["entries"]
            if entry["scheme"] == SCHEME
        ]

        self.assertEqual(
            set(values),
            {
                "trafficker",
                "smuggler",
                "guard",
                "chief-of-place",
                "broker",
                "driver",
            }
        )

    def test_known_actor_value_passes(self):
        result = self.validate_actor("trafficker")

        self.assertTrue(result["conforms"], result)
        self.assertEqual(result["issues"], [])

    def test_unknown_actor_generates_warning(self):
        result = self.validate_actor("unknown-role")
        report = build_researcher_report(result)

        self.assertEqual(
            report["status"], "passed_with_warnings"
        )
        self.assertEqual(report["counts"]["Warning"], 1)
        self.assertEqual(
            report["issues"][0]["value"], "unknown-role"
        )
        self.assertEqual(
            report["issues"][0]["field"], "actorType"
        )

    def test_unknown_scheme_rejected(self):
        with self.assertRaises(ValueError):
            build_literal_vocabulary_shapes(
                VOCAB_FILE,
                {"nonexistent-scheme": PROPERTY}
            )


if __name__ == "__main__":
    unittest.main()
