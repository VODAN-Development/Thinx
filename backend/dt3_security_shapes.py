"""D-T3 SHACL security shapes for actor RDF records.

Uses the format documented in dsip_team's DATA_PROTECTION.md.
The actor class and properties are configurable because
the final Thinx ontology namespace is not yet fixed.

No encryption, decryption, network access or RDF upload.
"""

from rdflib import Graph, BNode, Literal, URIRef
from rdflib.namespace import RDF, SH, XSD


ACTOR_ID_PATTERN = r"/actor/actor-[0-9a-f]{32}$"
CIPHERTEXT_PATTERN = r"^enc:v1:gAAAA"


def build_actor_security_shapes(
    actor_class_iri,
    encrypted_property_iris,
):
    """Validate actor identifiers and encrypted literals."""

    if (
        not isinstance(actor_class_iri, str)
        or not actor_class_iri.startswith(("http://", "https://"))
    ):
        raise ValueError("Expected an absolute actor class IRI.")

    properties = list(encrypted_property_iris)

    if not properties or len(properties) != len(set(properties)):
        raise ValueError("Expected unique encrypted properties.")

    for property_iri in properties:
        if (
            not isinstance(property_iri, str)
            or not property_iri.startswith(("http://", "https://"))
        ):
            raise ValueError("Expected absolute property IRIs.")

    graph = Graph()
    graph.bind("sh", SH)

    actor_shape = BNode()

    graph.add((actor_shape, RDF.type, SH.NodeShape))
    graph.add((
        actor_shape,
        SH.targetClass,
        URIRef(actor_class_iri),
    ))

    graph.add((actor_shape, SH.nodeKind, SH.IRI))
    graph.add((
        actor_shape,
        SH.pattern,
        Literal(ACTOR_ID_PATTERN),
    ))
    graph.add((actor_shape, SH.severity, SH.Violation))
    graph.add((
        actor_shape,
        SH.message,
        Literal(
            "Actor IRI must use the configured "
            "HMAC-based identifier format."
        ),
    ))

    for property_iri in properties:
        rule = BNode()

        graph.add((actor_shape, SH.property, rule))
        graph.add((
            rule,
            SH.path,
            URIRef(property_iri),
        ))
        graph.add((rule, SH.nodeKind, SH.Literal))
        graph.add((rule, SH.datatype, XSD.string))
        graph.add((
            rule,
            SH.pattern,
            Literal(CIPHERTEXT_PATTERN),
        ))
        graph.add((rule, SH.severity, SH.Violation))
        graph.add((
            rule,
            SH.message,
            Literal(
                "Sensitive actor field must contain "
                "an encrypted Fernet-format value."
            ),
        ))

    return graph
