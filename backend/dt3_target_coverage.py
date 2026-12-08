"""D-T3: Diagnostic coverage of explicit SHACL targets.

Reports whether SHACL shapes match RDF focus nodes.
Does not change upload permissions or RDF content.

Counts explicit RDF matches without RDFS/OWL inference.
"""

from rdflib import Graph, Namespace
from rdflib.namespace import RDF

SH = Namespace("http://www.w3.org/ns/shacl#")


def audit_target_coverage(data_file, shapes_file):
    data = Graph()
    data.parse(data_file, format="turtle")

    shapes = Graph()
    shapes.parse(shapes_file, format="turtle")

    shape_nodes = set(
        shapes.subjects(RDF.type, SH.NodeShape)
    ) | set(
        shapes.subjects(RDF.type, SH.PropertyShape)
    )

    results = []

    for shape in shape_nodes:
        matched = set()
        selectors = []

        for target in shapes.objects(shape, SH.targetClass):
            selectors.append("targetClass")
            matched.update(
                data.subjects(RDF.type, target)
            )

        for target in shapes.objects(
            shape, SH.targetSubjectsOf
        ):
            selectors.append("targetSubjectsOf")
            matched.update(
                data.subjects(target, None)
            )

        for target in shapes.objects(
            shape, SH.targetObjectsOf
        ):
            selectors.append("targetObjectsOf")
            matched.update(
                data.objects(None, target)
            )

        for target in shapes.objects(shape, SH.targetNode):
            selectors.append("targetNode")
            matched.add(target)

        # Nested property shapes often have no direct target.
        # Their coverage is governed by their parent shape.
        if not selectors:
            continue

        count = len(matched)

        results.append({
            "shape": str(shape),
            "target_selectors": sorted(set(selectors)),
            "matched_focus_nodes": count,
            "status": (
                "evaluated"
                if count > 0
                else "not_evaluated"
            ),
        })

    results.sort(key=lambda item: item["shape"])

    return {
        "direct_targeted_shapes": len(results),
        "evaluated_shapes": sum(
            item["status"] == "evaluated"
            for item in results
        ),
        "not_evaluated_shapes": sum(
            item["status"] == "not_evaluated"
            for item in results
        ),
        "details": results,
        "note": (
            "Diagnostic only: explicit target matches. "
            "No RDFS/OWL inference or nested-shape "
            "execution counting."
        ),
    }
