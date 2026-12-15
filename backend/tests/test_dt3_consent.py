"""D-T3 dataset-version consent validation tests.

Based on Emre's consent requirements.
Synthetic RDF only; namespace URIs are provisional.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, SH
from pyshacl import validate

from dt3_consent_shapes import build_dataset_consent_shapes


THINX = Namespace("https://example.org/thinx#")
HDS = Namespace("https://example.org/hds#")
PROV = Namespace("http://www.w3.org/ns/prov#")
DPV = Namespace("https://w3id.org/dpv#")


class TestDT3Consent(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.shapes = build_dataset_consent_shapes(
            dataset_version_class_iri=str(THINX.DatasetVersion),
            consent_class_iri=str(THINX.Consent),
            under_consent_iri=str(THINX.underConsent),
            data_owner_iri=str(HDS.hasDataOwner),
            purpose_iri=str(HDS.hasPurpose),
            restriction_iri=str(HDS.hasRestriction),
        )

    def make_data(
        self,
        consents=1,
        owner=True,
        owner_type=True,
        purpose=True,
        purpose_literal=False,
        restriction_literal=False,
    ):
        graph = Graph()
        version = URIRef("https://example.org/data/version/1")

        graph.add((version, RDF.type, THINX.DatasetVersion))

        for index in range(consents):
            consent = URIRef(
                f"https://example.org/data/consent/{index}"
            )
            graph.add((version, THINX.underConsent, consent))
            graph.add((consent, RDF.type, THINX.Consent))

        if owner:
            researcher = URIRef(
                "https://example.org/data/researcher/1"
            )
            graph.add((version, HDS.hasDataOwner, researcher))

            if owner_type:
                graph.add((researcher, RDF.type, PROV.Agent))

        if purpose:
            if purpose_literal:
                value = Literal("research")
            else:
                value = URIRef("https://example.org/purpose/1")
                graph.add((value, RDF.type, DPV.Purpose))

            graph.add((version, HDS.hasPurpose, value))

        if restriction_literal:
            graph.add((
                version,
                HDS.hasRestriction,
                Literal("restricted"),
            ))

        return graph

    def check(self, options, expected_conforms, severity=None):
        conforms, report, report_text = validate(
            data_graph=self.make_data(**options),
            shacl_graph=self.shapes,
            inference="none",
            allow_warnings=True,
        )

        self.assertEqual(
            conforms, expected_conforms, report_text
        )

        severities = set(
            report.objects(None, SH.resultSeverity)
        )

        if severity is not None:
            self.assertIn(severity, severities, report_text)

        return severities

    def test_valid_consent(self):
        severities = self.check({}, True)
        self.assertNotIn(SH.Violation, severities)
        self.assertNotIn(SH.Warning, severities)

    # Ali begin: Optional consent: a missing consent warns without blocking
    def test_missing_consent_warning(self):
        self.check(
            {"consents": 0}, True, SH.Warning
        )
    # Ali end: Optional consent

    def test_multiple_consents_blocked(self):
        self.check(
            {"consents": 2}, False, SH.Violation
        )

    def test_missing_owner_blocked(self):
        self.check(
            {"owner": False}, False, SH.Violation
        )

    def test_wrong_owner_type_blocked(self):
        self.check(
            {"owner_type": False}, False, SH.Violation
        )

    def test_missing_purpose_warning(self):
        self.check(
            {"purpose": False}, True, SH.Warning
        )

    def test_invalid_purpose_warning(self):
        self.check(
            {"purpose_literal": True}, True, SH.Warning
        )

    def test_literal_restriction_blocked(self):
        self.check(
            {"restriction_literal": True},
            False,
            SH.Violation,
        )


if __name__ == "__main__":
    unittest.main()
