"""D-T3 SHACL validation for interview-place identifiers.

Only objects of the configured interview-place relationship
are validated. Ordinary event locations are not targeted.

The relationship URI is configurable until the mapping is
finalised. No database access, encryption or RDF upload.
"""

from rdflib import Graph, BNode, Literal, URIRef
from rdflib.namespace import RDF, SH


PLACE_ID_PATTERN = r"/place/place-[0-9a-f]{32}$"


def build_interview_place_iri_shape(
    interview_place_relationship_iri,
):
    """Return SHACL shapes for interview-place IRIs."""

    if (
        not isinstance(interview_place_relationship_iri, str)
        or not interview_place_relationship_iri.startswith(
            ("http://", "https://")
        )
    ):
        raise ValueError(
            "Expected an absolute relationship IRI."
        )

    graph = Graph()
    graph.bind("sh", SH)

    shape = BNode()

    graph.add((shape, RDF.type, SH.NodeShape))

    graph.add((
        shape,
        SH.targetObjectsOf,
        URIRef(interview_place_relationship_iri),
    ))

    graph.add((shape, SH.nodeKind, SH.IRI))

    graph.add((
        shape,
        SH.pattern,
        Literal(PLACE_ID_PATTERN),
    ))

    graph.add((
        shape,
        SH.severity,
        SH.Violation,
    ))

    graph.add((
        shape,
        SH.message,
        Literal(
            "Interview-place IRI must use the "
            "HMAC-based place identifier format."
        ),
    ))

    return graph
