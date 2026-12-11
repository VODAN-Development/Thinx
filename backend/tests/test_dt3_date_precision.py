"""D-T3 date precision consistency SHACL tests.

Based on dsip_team's flexible date requirements.
Synthetic RDF only; provisional ontology IRIs.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rdflib import Graph, Namespace, Literal
from rdflib.namespace import RDF, SH, XSD
from pyshacl import validate

from dt3_date_precision_shapes import (
    build_date_precision_shapes,
)


EX = Namespace("https://example.org/test#")
THINX = Namespace("https://example.org/thinx#")
SCHEMA = Namespace("http://schema.org/")


class TestDT3DatePrecision(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.shapes = build_date_precision_shapes(
            event_class_iri=str(EX.TraffickingEvent),
            precision_iri=str(THINX.datePrecision),
            start_date_iri=str(SCHEMA.startDate),
            end_date_iri=str(SCHEMA.endDate),
            earliest_iri=str(THINX.dateEarliest),
            latest_iri=str(THINX.dateLatest),
        )

    def check(self, precision, properties, expected_warning):
        graph = Graph()

        graph.add((
            EX.event1,
            RDF.type,
            EX.TraffickingEvent,
        ))

        graph.add((
            EX.event1,
            THINX.datePrecision,
            Literal(precision),
        ))

        for predicate, value in properties:
            graph.add((EX.event1, predicate, value))

        conforms, report, report_text = validate(
            data_graph=graph,
            shacl_graph=self.shapes,
            inference="none",
            advanced=True,
            allow_warnings=True,
        )

        severities = set(
            report.objects(None, SH.resultSeverity)
        )

        self.assertTrue(conforms, report_text)

        self.assertEqual(
            SH.Warning in severities,
            expected_warning,
            report_text,
        )

        self.assertNotIn(
            SH.Violation,
            severities,
            report_text,
        )

    def test_day_with_date(self):
        self.check("day", [
            (
                SCHEMA.startDate,
                Literal("2024-03-15", datatype=XSD.date),
            ),
        ], False)

    def test_day_with_datetime(self):
        self.check("day", [
            (
                SCHEMA.startDate,
                Literal(
                    "2024-03-15T12:00:00",
                    datatype=XSD.dateTime,
                ),
            ),
        ], False)

    def test_month_with_yearmonth(self):
        self.check("month", [
            (
                SCHEMA.startDate,
                Literal("2024-03", datatype=XSD.gYearMonth),
            ),
        ], False)

    def test_year_with_gyear(self):
        self.check("year", [
            (
                SCHEMA.startDate,
                Literal("2024", datatype=XSD.gYear),
            ),
        ], False)

    def test_range_with_both_boundaries(self):
        self.check("range", [
            (
                THINX.dateEarliest,
                Literal("2024-01-01", datatype=XSD.date),
            ),
            (
                THINX.dateLatest,
                Literal("2024-12-31", datatype=XSD.date),
            ),
        ], False)

    def test_month_with_year_warning(self):
        self.check("month", [
            (
                SCHEMA.startDate,
                Literal("2024", datatype=XSD.gYear),
            ),
        ], True)

    def test_incomplete_range_warning(self):
        self.check("range", [
            (
                THINX.dateEarliest,
                Literal("2024-01-01", datatype=XSD.date),
            ),
        ], True)

    def test_year_without_parsed_date_warning(self):
        self.check("year", [], True)


if __name__ == "__main__":
    unittest.main()
