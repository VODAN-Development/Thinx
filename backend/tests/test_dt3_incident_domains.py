"""D-T3 incident-domain tests using dsip_team's vocabulary reference.

Synthetic RDF only. No AllegroGraph connection.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dt3_iri_vocabulary_shapes import build_iri_vocabulary_shapes
from dt3_shacl_validation import validate_rdf
from dt3_validation_report import build_researcher_report


VOCAB = (
    Path(__file__).resolve().parents[1]
    / "dt3_on_top_vocab_reference.json"
)

SCHEME = "Incident domain (hdsdom, Liam)"

HDS = (
    "https://vodan-development.github.io/"
    "HDS-Centralized-Common-Data-Model/hds-cdm.ttl#"
)

HDSDOM = (
    "https://vodan-development.github.io/"
    "HDS-Centralized-Common-Data-Model/incident-domains.ttl#"
)


class TestDT3IncidentDomains(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

        shapes = build_iri_vocabulary_shapes(
            VOCAB,
            SCHEME,
            HDS + "incidentDomain",
            HDSDOM,
        )

        self.shapes = self.folder / "shapes.ttl"
        shapes.serialize(
            destination=str(self.shapes),
            format="turtle",
        )

    def check_domain(self, value):
        data = """
@prefix hds: <%s> .
@prefix hdsdom: <%s> .

<urn:synthetic:event:1>
    hds:incidentDomain %s .
""" % (HDS, HDSDOM, value)

        path = self.folder / "data.ttl"
        path.write_text(data, encoding="utf-8")

        result = validate_rdf(str(path), str(self.shapes))
        return build_researcher_report(result)

    def test_known_domain_accepted(self):
        report = self.check_domain(
            "hdsdom:humanTrafficking"
        )
        self.assertEqual(report["status"], "passed")
        self.assertTrue(report["can_upload"])

    def test_unknown_domain_warning(self):
        report = self.check_domain(
            "hdsdom:unknownDomain"
        )
        self.assertEqual(
            report["status"], "passed_with_warnings"
        )
        self.assertGreaterEqual(
            report["counts"]["Warning"], 1
        )
        self.assertTrue(report["can_upload"])

    def test_literal_rejected(self):
        report = self.check_domain(
            '"humanTrafficking"'
        )
        self.assertEqual(report["status"], "blocked")
        self.assertGreaterEqual(
            report["counts"]["Violation"], 1
        )
        self.assertFalse(report["can_upload"])

    def test_missing_domain_not_mandatory_yet(self):
        data = """
@prefix ex: <https://example.org/test#> .

ex:event1 a ex:Event .
"""

        path = self.folder / "missing.ttl"
        path.write_text(data, encoding="utf-8")

        result = validate_rdf(
            str(path), str(self.shapes)
        )

        self.assertTrue(result["conforms"], result)


if __name__ == "__main__":
    unittest.main()
