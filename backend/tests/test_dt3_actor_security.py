"""D-T3 actor encryption and HMAC IRI format tests.

Based on dsip_team's data protection implementation.
Synthetic RDF only; no real identities or encryption keys.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rdflib.namespace import FOAF

from dt3_security_shapes import build_actor_security_shapes
from dt3_shacl_validation import validate_rdf


THINX = "https://example.org/thinx#"

GOOD_ID = "actor-" + "0123456789abcdef" * 2

GOOD_IRI = (
    "https://example.org/dataset/v1/actor/" + GOOD_ID
)

BAD_IRI = (
    "https://example.org/dataset/v1/actor/John_Smith"
)

ENCRYPTED = '"enc:v1:gAAAAsyntheticTestToken"'


class TestDT3ActorSecurity(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        folder = Path(self.temp.name)

        self.data = folder / "actor.ttl"
        self.shapes = folder / "security_shapes.ttl"

        graph = build_actor_security_shapes(
            THINX + "Actor",
            [
                str(FOAF.name),
                THINX + "alias",
                THINX + "traffickerRaw",
            ],
        )

        graph.serialize(
            destination=str(self.shapes),
            format="turtle",
        )

    def check_actor(self, iri, name, alias, raw):
        rdf = f"""
@prefix thinx: <{THINX}> .
@prefix foaf: <http://xmlns.com/foaf/0.1/> .

<{iri}> a thinx:Actor ;
    foaf:name {name} ;
    thinx:alias {alias} ;
    thinx:traffickerRaw {raw} .
"""

        self.data.write_text(rdf, encoding="utf-8")

        result = validate_rdf(
            str(self.data),
            str(self.shapes),
        )

        self.assertIsNone(result["error"], result)

        return result

    def test_encrypted_actor_accepted(self):
        result = self.check_actor(
            GOOD_IRI,
            ENCRYPTED,
            ENCRYPTED,
            ENCRYPTED,
        )

        self.assertTrue(result["conforms"], result)

    def test_plaintext_name_blocked(self):
        result = self.check_actor(
            GOOD_IRI,
            '"John Smith"',
            ENCRYPTED,
            ENCRYPTED,
        )

        self.assertFalse(result["conforms"], result)

    def test_plaintext_alias_blocked(self):
        result = self.check_actor(
            GOOD_IRI,
            ENCRYPTED,
            '"John"',
            ENCRYPTED,
        )

        self.assertFalse(result["conforms"], result)

    def test_plaintext_raw_twin_blocked(self):
        result = self.check_actor(
            GOOD_IRI,
            ENCRYPTED,
            ENCRYPTED,
            '"original name"',
        )

        self.assertFalse(result["conforms"], result)

    def test_name_based_actor_iri_blocked(self):
        result = self.check_actor(
            BAD_IRI,
            ENCRYPTED,
            ENCRYPTED,
            ENCRYPTED,
        )

        self.assertFalse(result["conforms"], result)


if __name__ == "__main__":
    unittest.main()
