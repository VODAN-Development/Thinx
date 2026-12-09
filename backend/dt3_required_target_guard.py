"""D-T3 required SHACL target coverage guard.

Checks that mandatory RDF classes:
1. Exist explicitly in the RDF data.
2. Are targeted by an explicit SHACL NodeShape.

No RDFS/OWL inference.
Optional classes are not required to be present.
No database or network access.
"""

from rdflib import Graph, URIRef
from rdflib.namespace import RDF, SH


class RequiredTargetCoverageError(ValueError):
    """Mandatory SHACL target was not evaluated."""


def check_required_targets(
    data_file,
    shapes_file,
    required_class_iris,
):
    """Fail if a required class has no data or SHACL target."""

    if (
        not isinstance(required_class_iris, (list, tuple))
        or not required_class_iris
    ):
        raise ValueError(
            "At least one required class must be configured."
        )

    if len(required_class_iris) != len(set(required_class_iris)):
        raise ValueError("Duplicate required classes.")

    for iri in required_class_iris:
        if (
            not isinstance(iri, str)
            or not iri.startswith(("http://", "https://"))
            or any(c.isspace() or c in '<>"{}\\' for c in iri)
        ):
            raise ValueError("Invalid required class IRI.")

    data = Graph()
    data.parse(str(data_file), format="turtle")

    shapes = Graph()
    shapes.parse(str(shapes_file), format="turtle")

    details = []

    for iri in required_class_iris:
        rdf_class = URIRef(iri)

        matching_nodes = set(
            data.subjects(RDF.type, rdf_class)
        )

        matching_shapes = {
            shape
            for shape in shapes.subjects(
                SH.targetClass,
                rdf_class,
            )
            if (shape, RDF.type, SH.NodeShape) in shapes
        }

        if not matching_shapes:
            raise RequiredTargetCoverageError(
                "Mandatory class has no explicit SHACL "
                "NodeShape target: " + iri
            )

        if not matching_nodes:
            raise RequiredTargetCoverageError(
                "Mandatory SHACL class has no matching "
                "RDF records: " + iri
            )

        details.append({
            "class_iri": iri,
            "matched_focus_nodes": len(matching_nodes),
            "matching_shapes": len(matching_shapes),
        })

    return {
        "required_targets_passed": True,
        "details": details,
    }
