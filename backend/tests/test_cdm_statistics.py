import unittest
from unittest.mock import Mock

from rdflib import Dataset, Namespace, URIRef, Literal
from rdflib.namespace import RDF, DCTERMS

from utils.allegrograph import AllegroGraphClient

HDS = Namespace(
    "https://vodan-development.github.io/"
    "HDS-Centralized-Common-Data-Model/hds-cdm.ttl#"
)

THINX = Namespace("https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#")
SCHEMA = Namespace("http://schema.org/")
EX = Namespace("https://example.test/")


class TestCDMStatistics(unittest.TestCase):

    def setUp(self):
        self.dataset = Dataset()

        for version, incident, place in [
            (EX.version1, EX.incident1, EX.town),
            (EX.version1, EX.incident2, EX.town),
            (EX.version2, EX.incident3, EX.city),
        ]:
            graph = self.dataset.graph(version)

            assertion = URIRef(
                str(incident) + "/location"
            )

            triples = [
                (version, RDF.type, THINX.DatasetVersion),
                (incident, RDF.type, HDS.Incident),
                (incident, DCTERMS.isPartOf, version),
                (incident, SCHEMA.location, place),
                (place, RDF.type, DCTERMS.Location),
                (incident, HDS.hasLocation, assertion),
                (assertion, RDF.type, HDS.LocationAssertion),
                (assertion, HDS.locationType, HDS.incidentLocation),
                (assertion, HDS.standardisedLocation, Literal(str(place))),
            ]

            for triple in triples:
                graph.add(triple)

        self.graph = self.dataset.graph(EX.version1)

        self.graph.add(
            (EX.interviewee, RDF.type, THINX.Interviewee)
        )

        self.graph.add(
            (EX.incident1, THINX.interviewee, EX.interviewee)
        )

        self.client = AllegroGraphClient(
            "allegrograph", 10035, "mock", "mock", "mock"
        )

        self.connection = Mock()

        self.connection.size.return_value = len(
            list(self.dataset.quads((None, None, None, None)))
        )

        self.client.connection = self.connection

        def execute(query, close_after=False):
            result = self.dataset.query(query)

            return [
                {"count": row[0].n3()}
                for row in result
            ]

        self.client.execute_query = Mock(
            side_effect=execute
        )

    def test_shared_location_count(self):
        stats = self.client.get_statistics()

        self.assertEqual(stats["total_incidents"], 3)
        self.assertEqual(stats["total_locations"], 2)
        self.assertEqual(stats["total_victims"], 0)
        self.assertEqual(stats["total_interviewees"], 1)

        self.connection.close.assert_called_once()

    def test_explicit_victim_classification(self):
        self.graph.add(
            (EX.incident1, HDS.involves, EX.victim)
        )

        self.graph.add(
            (EX.victim, RDF.type, HDS.Person)
        )

        self.graph.add(
            (EX.victim, HDS.actorType, Literal("victim"))
        )

        stats = self.client.get_statistics()

        self.assertEqual(stats["total_victims"], 1)
        self.assertEqual(stats["total_interviewees"], 1)

    def test_query_failure_is_not_reported_as_zero(self):
        self.client.execute_query.side_effect = RuntimeError(
            "Synthetic query failure"
        )

        with self.assertRaises(RuntimeError):
            self.client.get_statistics()

        self.connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
