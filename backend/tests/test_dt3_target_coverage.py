"""D-T3 explicit SHACL target coverage tests.

Synthetic RDF only. No network or AllegroGraph.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1])
)

from dt3_target_coverage import audit_target_coverage


PREFIXES = """
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/dt3-test#> .
"""


class TestDT3TargetCoverage(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def audit(self, data, shapes):
        data_path = self.folder / "data.ttl"
        shapes_path = self.folder / "shapes.ttl"

        data_path.write_text(
            PREFIXES + data, encoding="utf-8"
        )
        shapes_path.write_text(
            PREFIXES + shapes, encoding="utf-8"
        )

        return audit_target_coverage(
            str(data_path), str(shapes_path)
        )

    def test_property_target_matched(self):
        result = self.audit(
            "ex:event1 ex:incidentDomain ex:humanTrafficking .",
            """
ex:DomainShape a sh:NodeShape ;
    sh:targetSubjectsOf ex:incidentDomain ;
    sh:property [
        sh:path ex:incidentDomain ;
        sh:nodeKind sh:IRI
    ] .
""",
        )

        self.assertEqual(result["evaluated_shapes"], 1)
        self.assertEqual(result["not_evaluated_shapes"], 0)
        self.assertEqual(
            result["details"][0]["matched_focus_nodes"], 1
        )

    def test_property_target_not_matched(self):
        result = self.audit(
            'ex:event1 ex:type "Trafficking" .',
            """
ex:DomainShape a sh:NodeShape ;
    sh:targetSubjectsOf ex:incidentDomain ;
    sh:property [
        sh:path ex:incidentDomain ;
        sh:nodeKind sh:IRI
    ] .
""",
        )

        self.assertEqual(result["evaluated_shapes"], 0)
        self.assertEqual(result["not_evaluated_shapes"], 1)
        self.assertEqual(
            result["details"][0]["status"],
            "not_evaluated",
        )

    def test_class_target_matched(self):
        result = self.audit(
            "ex:event1 a ex:TraffickingEvent .",
            """
ex:EventShape a sh:NodeShape ;
    sh:targetClass ex:TraffickingEvent ;
    sh:property [ sh:path ex:startDate ] .
""",
        )

        self.assertEqual(result["evaluated_shapes"], 1)
        self.assertEqual(
            result["details"][0]["matched_focus_nodes"], 1
        )

    def test_overlapping_targets_count_node_once(self):
        result = self.audit(
            """
ex:event1 a ex:TraffickingEvent ;
    ex:incidentDomain ex:humanTrafficking .

ex:event2 a ex:TraffickingEvent .
""",
            """
ex:EventShape a sh:NodeShape ;
    sh:targetClass ex:TraffickingEvent ;
    sh:targetSubjectsOf ex:incidentDomain ;
    sh:property [ sh:path ex:incidentDomain ] .
""",
        )

        self.assertEqual(result["evaluated_shapes"], 1)
        self.assertEqual(
            result["details"][0]["matched_focus_nodes"], 2
        )


if __name__ == "__main__":
    unittest.main()
