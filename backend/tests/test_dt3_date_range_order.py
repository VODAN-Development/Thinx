"""D-T3 chronological date range SHACL tests.

Synthetic RDF only. No real data, database or upload.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rdflib import Graph, Namespace, Literal
from rdflib.namespace import RDF, SH, XSD
from pyshacl import validate

from dt3_date_range_order_shapes import (
    build_date_range_order_shapes,
)


EX = Namespace("https://example.org/test#")
THINX = Namespace("https://example.org/thinx#")


class TestDT3DateRangeOrder(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.shapes = build_date_range_order_shapes(
            event_class_iri=str(EX.TraffickingEvent),
            earliest_iri=str(THINX.dateEarliest),
            latest_iri=str(THINX.dateLatest),
        )

    def check_range(
        self,
        earliest,
        latest,
        expected_conforms,
    ):
        graph = Graph()
        graph.add((
            EX.event1,
            RDF.type,
            EX.TraffickingEvent,
        ))

        if earliest is not None:
            graph.add((
                EX.event1,
                THINX.dateEarliest,
                Literal(earliest, datatype=XSD.date),
            ))

        if latest is not None:
            graph.add((
                EX.event1,
                THINX.dateLatest,
                Literal(latest, datatype=XSD.date),
            ))

        conforms, report, report_text = validate(
            data_graph=graph,
            shacl_graph=self.shapes,
            inference="none",
            advanced=True,
        )

        self.assertEqual(
            conforms,
            expected_conforms,
            report_text,
        )

        severities = set(
            report.objects(None, SH.resultSeverity)
        )

        if expected_conforms:
            self.assertNotIn(
                SH.Violation,
                severities,
                report_text,
            )
        else:
            self.assertIn(
                SH.Violation,
                severities,
                report_text,
            )

    def test_correct_date_range(self):
        self.check_range(
            "2024-01-01",
            "2024-12-31",
            True,
        )

    def test_reversed_date_range_blocked(self):
        self.check_range(
            "2024-12-31",
            "2024-01-01",
            False,
        )

    def test_missing_boundaries_allowed(self):
        self.check_range(
            None,
            None,
            True,
        )


if __name__ == "__main__":
    unittest.main()
