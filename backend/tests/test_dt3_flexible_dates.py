"""D-T3 flexible and approximate date SHACL tests.

Based on dsip_team's date-handling requirements.
Synthetic RDF only; ontology IRIs are provisional.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rdflib import Graph, Namespace, Literal
from rdflib.namespace import RDF, SH, XSD
from pyshacl import validate

from dt3_flexible_date_shapes import build_flexible_date_shapes


THINX = Namespace("https://example.org/thinx#")
EX = Namespace("https://example.org/test#")
SCHEMA = Namespace("http://schema.org/")


class TestDT3FlexibleDates(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.shapes = build_flexible_date_shapes(
            event_class_iri=str(EX.TraffickingEvent),
            start_date_iri=str(SCHEMA.startDate),
            end_date_iri=str(SCHEMA.endDate),
            raw_date_iri=str(THINX.dateOfEventRaw),
            earliest_iri=str(THINX.dateEarliest),
            latest_iri=str(THINX.dateLatest),
            precision_iri=str(THINX.datePrecision),
        )

    def check(
        self,
        properties,
        expected_conforms,
        expected_warning=False,
    ):
        graph = Graph()
        graph.add((EX.event1, RDF.type, EX.TraffickingEvent))

        for predicate, value in properties:
            graph.add((EX.event1, predicate, value))

        conforms, report, report_text = validate(
            data_graph=graph,
            shacl_graph=self.shapes,
            inference="none",
            allow_warnings=True,
        )

        severities = set(
            report.objects(None, SH.resultSeverity)
        )

        self.assertEqual(
            conforms, expected_conforms, report_text
        )
        self.assertEqual(
            SH.Warning in severities,
            expected_warning,
            report_text,
        )
        self.assertEqual(
            SH.Violation in severities,
            not expected_conforms,
            report_text,
        )

    def test_year_month_accepted(self):
        self.check([
            (
                SCHEMA.startDate,
                Literal("2024-03", datatype=XSD.gYearMonth),
            ),
        ], True)

    def test_year_accepted(self):
        self.check([
            (
                SCHEMA.startDate,
                Literal("2024", datatype=XSD.gYear),
            ),
        ], True)

    def test_unparsed_raw_date_warning(self):
        self.check([
            (
                THINX.dateOfEventRaw,
                Literal("sometime in 2024"),
            ),
        ], True, expected_warning=True)

    def test_raw_and_parsed_date_accepted(self):
        self.check([
            (
                THINX.dateOfEventRaw,
                Literal("March 2024"),
            ),
            (
                SCHEMA.startDate,
                Literal("2024-03", datatype=XSD.gYearMonth),
            ),
            (
                THINX.datePrecision,
                Literal("month"),
            ),
        ], True)

    def test_date_range_accepted(self):
        self.check([
            (
                THINX.dateOfEventRaw,
                Literal("sometime in 2024"),
            ),
            (
                THINX.dateEarliest,
                Literal("2024-01-01", datatype=XSD.date),
            ),
            (
                THINX.dateLatest,
                Literal("2024-12-31", datatype=XSD.date),
            ),
            (
                THINX.datePrecision,
                Literal("range"),
            ),
        ], True)

    def test_invalid_precision_blocked(self):
        self.check([
            (
                SCHEMA.startDate,
                Literal("2024", datatype=XSD.gYear),
            ),
            (
                THINX.datePrecision,
                Literal("unknown"),
            ),
        ], False)

    def test_wrong_date_datatype_blocked(self):
        self.check([
            (
                SCHEMA.startDate,
                Literal("2024"),
            ),
        ], False)


if __name__ == "__main__":
    unittest.main()
