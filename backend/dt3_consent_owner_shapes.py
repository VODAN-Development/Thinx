"""THINX-specific consent-to-owner consistency validation."""

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import RDF, SH


def build_consent_owner_link_shape(
    dataset_version_class,
    under_consent_property,
    data_owner_property,
):
    """Require the consent owner, where a consent is given, to match the dataset version owner."""

    graph = Graph()
    graph.bind("sh", SH)

    shape = BNode()
    rule = BNode()
    path = BNode()

    graph.add((shape, RDF.type, SH.NodeShape))

    # Ali begin: Optional consent: only dataset versions that name a consent are checked
    graph.add((
        shape,
        SH.targetSubjectsOf,
        URIRef(under_consent_property),
    ))
    # Ali end: Optional consent

    graph.add((shape, SH.property, rule))

    Collection(
        graph,
        path,
        [
            URIRef(under_consent_property),
            URIRef(data_owner_property),
        ],
    )

    graph.add((rule, SH.path, path))
    graph.add((rule, SH.minCount, Literal(1)))
    graph.add((rule, SH.maxCount, Literal(1)))

    graph.add((
        rule,
        SH.equals,
        URIRef(data_owner_property),
    ))

    graph.add((rule, SH.severity, SH.Violation))

    graph.add((
        rule,
        SH.message,
        Literal(
            "Consent must explicitly reference the same "
            "data owner as the dataset version."
        ),
    ))

    return graph
