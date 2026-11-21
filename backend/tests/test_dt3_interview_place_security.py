"""D-T3 interview-place HMAC identifier tests.

Synthetic RDF only. The relationship IRI is provisional.
No real research data, encryption keys, or network access.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dt3_interview_place_shapes import build_interview_place_iri_shape
from dt3_shacl_validation import validate_rdf


THINX = "https://example.org/thinx#"
RELATIONSHIP = THINX + "interviewPlace"

GOOD_PLACE = (
    "https://example.org/dataset/v1/place/place-"
    + "0123456789abcdef" * 2
)

BAD_NAME = "https://example.org/dataset/v1/place/John_Home"
BAD_FORMAT = "https://example.org/dataset/v1/place/place-123"
EVENT_PLACE = "https://example.org/dataset/v1/place/kassala"


class TestDT3InterviewPlaceSecurity(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        folder = Path(self.temp.name)
        self.data = folder / "data.ttl"
        self.shapes = folder / "shapes.ttl"

        graph = build_interview_place_iri_shape(RELATIONSHIP)
        graph.serialize(
            destination=str(self.shapes),
            format="turtle",
        )

    def check_place(self, relation, place):
        rdf = f"""
@prefix thinx: <{THINX}> .

<https://example.org/interview/1>
    thinx:{relation} <{place}> .
"""
        self.data.write_text(rdf, encoding="utf-8")

        result = validate_rdf(
            str(self.data),
            str(self.shapes),
        )

        self.assertIsNone(result["error"], result)
        return result

    def test_valid_interview_place(self):
        result = self.check_place(
            "interviewPlace", GOOD_PLACE
        )
        self.assertTrue(result["conforms"], result)

    def test_personal_name_blocked(self):
        result = self.check_place(
            "interviewPlace", BAD_NAME
        )
        self.assertFalse(result["conforms"], result)

    def test_invalid_hmac_format_blocked(self):
        result = self.check_place(
            "interviewPlace", BAD_FORMAT
        )
        self.assertFalse(result["conforms"], result)

    def test_normal_event_place_allowed(self):
        result = self.check_place(
            "eventLocation", EVENT_PLACE
        )
        self.assertTrue(result["conforms"], result)


if __name__ == "__main__":
    unittest.main()
