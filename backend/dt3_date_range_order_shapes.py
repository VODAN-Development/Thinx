"""D-T3 chronological order validation for date ranges.

Checks that an xsd:date earliest boundary is not
later than an xsd:date latest boundary.

Other date precisions are left for separate rules.
Synthetic/offline validation only.
"""

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import RDF, SH


def build_date_range_order_shapes(
    event_class_iri,
    earliest_iri,
    latest_iri,
):
    iris = (
        event_class_iri,
        earliest_iri,
        latest_iri,
    )

    for iri in iris:
        if (
            not isinstance(iri, str)
            or not iri.startswith(("http://", "https://"))
            or any(
                char.isspace() or char in '<>"{}\\'
                for char in iri
            )
        ):
            raise ValueError("Invalid absolute RDF IRI.")

    graph = Graph()
    graph.bind("sh", SH)

    shape = BNode()
    constraint = BNode()

    graph.add((shape, RDF.type, SH.NodeShape))
    graph.add((
        shape,
        SH.targetClass,
        URIRef(event_class_iri),
    ))

    graph.add((shape, SH.sparql, constraint))
    graph.add((
        constraint,
        SH.severity,
        SH.Violation,
    ))
    graph.add((
        constraint,
        SH.message,
        Literal(
            "dateEarliest must not be later "
            "than dateLatest."
        ),
    ))

    query = f"""
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>

SELECT $this
WHERE {{
    $this <{earliest_iri}> ?earliest .
    $this <{latest_iri}> ?latest .

    FILTER (
        DATATYPE(?earliest) = xsd:date &&
        DATATYPE(?latest) = xsd:date &&
        ?earliest > ?latest
    )
}}
"""

    graph.add((
        constraint,
        SH.select,
        Literal(query),
    ))

    return graph
