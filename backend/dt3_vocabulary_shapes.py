"""D-T3: Generate SHACL warnings from external vocabulary lists.

Designed for literal-valued RDF properties.
Other vocabulary representations, such as SKOS concept IRIs,
must be configured and tested separately.
"""

import json
from collections import defaultdict
from pathlib import Path

from rdflib import Graph, BNode, Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import RDF, SH


def build_literal_vocabulary_shapes(
    vocabulary_file, scheme_properties
):
    """Build non-blocking SHACL shapes from JSON vocabularies.

    scheme_properties maps a vocabulary scheme name to the
    full RDF property IRI. Nothing is published or uploaded.
    """

    with Path(vocabulary_file).open(
        encoding="utf-8-sig"
    ) as handle:
        document = json.load(handle)

    entries = document.get("entries")

    if not isinstance(entries, list) or not entries:
        raise ValueError("Vocabulary entries are missing.")

    grouped = defaultdict(list)

    for entry in entries:
        scheme = entry.get("scheme")
        code = entry.get("code")

        if (
            not isinstance(scheme, str)
            or not scheme.strip()
            or not isinstance(code, str)
            or not code.strip()
        ):
            raise ValueError("Invalid vocabulary scheme or code.")

        if code in grouped[scheme]:
            raise ValueError(
                "Duplicate vocabulary code: " + scheme + "/" + code
            )

        grouped[scheme].append(code)

    graph = Graph()
    graph.bind("sh", SH)

    for scheme, property_iri in scheme_properties.items():
        if scheme not in grouped:
            raise ValueError(
                "Unknown vocabulary scheme: " + scheme
            )

        if not isinstance(property_iri, str) or not (
            property_iri.startswith("http://")
            or property_iri.startswith("https://")
        ):
            raise ValueError("Expected a full RDF property IRI.")

        predicate = URIRef(property_iri)

        node_shape = BNode()
        property_shape = BNode()
        allowed_values = BNode()

        graph.add((node_shape, RDF.type, SH.NodeShape))
        graph.add((node_shape, SH.targetSubjectsOf, predicate))
        graph.add((node_shape, SH.property, property_shape))
        graph.add((property_shape, SH.path, predicate))
        graph.add((property_shape, SH.severity, SH.Warning))
        graph.add((
            property_shape,
            SH.message,
            Literal(
                scheme
                + ": value is not in the proposed vocabulary; "
                + "researcher review required."
            )
        ))

        Collection(
            graph,
            allowed_values,
            [Literal(code) for code in grouped[scheme]]
        )

        graph.add((property_shape, SH["in"], allowed_values))

    if len(graph) == 0:
        raise ValueError("No vocabulary shapes generated.")

    return graph
