"""D-T3: SHACL shapes for vocabulary values represented by RDF IRIs."""

import json
from pathlib import Path

from rdflib import Graph, BNode, Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import RDF, SH


def build_iri_vocabulary_shapes(
    vocabulary_file, scheme, property_iri, concept_namespace
):
    """Generate structure and vocabulary checks separately."""

    with Path(vocabulary_file).open(
        encoding="utf-8-sig"
    ) as handle:
        document = json.load(handle)

    if not isinstance(document.get("entries"), list):
        raise ValueError("Vocabulary entries missing.")

    for value in (property_iri, concept_namespace):
        if not isinstance(value, str) or not value.startswith(
            ("https://", "http://")
        ):
            raise ValueError("Expected an absolute RDF namespace/IRI.")

    if not concept_namespace.endswith(("#", "/")):
        raise ValueError("Concept namespace must end in # or /.")

    codes = [
        entry["code"]
        for entry in document["entries"]
        if entry.get("scheme") == scheme
    ]

    if not codes or any(
        not isinstance(code, str) or not code.strip()
        for code in codes
    ) or len(codes) != len(set(codes)):
        raise ValueError("Invalid or missing concept vocabulary.")

    graph = Graph()
    graph.bind("sh", SH)

    predicate = URIRef(property_iri)
    shape = BNode()
    type_rule = BNode()
    vocab_rule = BNode()
    values = BNode()

    graph.add((shape, RDF.type, SH.NodeShape))
    graph.add((shape, SH.targetSubjectsOf, predicate))

    # Structural error: an RDF resource is required.
    graph.add((shape, SH.property, type_rule))
    graph.add((type_rule, SH.path, predicate))
    graph.add((type_rule, SH.nodeKind, SH.IRI))
    graph.add((type_rule, SH.severity, SH.Violation))
    graph.add((
        type_rule, SH.message,
        Literal("This field must reference a concept IRI.")
    ))

    # Vocabulary difference: researcher review, not automatic rejection.
    graph.add((shape, SH.property, vocab_rule))
    graph.add((vocab_rule, SH.path, predicate))
    graph.add((vocab_rule, SH.severity, SH.Warning))
    graph.add((
        vocab_rule, SH.message,
        Literal("Concept is outside the reference vocabulary; researcher review required.")
    ))

    Collection(
        graph,
        values,
        [URIRef(concept_namespace + code) for code in codes]
    )
    graph.add((vocab_rule, SH["in"], values))

    return graph
