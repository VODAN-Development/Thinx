"""D-T3 date precision consistency checks.

Reports Warning for inconsistent precision metadata.
Does not block approximate or uncertain dates.

All ontology IRIs are configurable.
No network access or data upload.
"""

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import RDF, SH


def build_date_precision_shapes(
    event_class_iri,
    precision_iri,
    start_date_iri,
    end_date_iri,
    earliest_iri,
    latest_iri,
):
    iris = (
        event_class_iri,
        precision_iri,
        start_date_iri,
        end_date_iri,
        earliest_iri,
        latest_iri,
    )

    for iri in iris:
        if (
            not isinstance(iri, str)
            or not iri.startswith(("http://", "https://"))
            or any(c.isspace() or c in '<>"{}\\' for c in iri)
        ):
            raise ValueError("Invalid absolute RDF IRI.")

    graph = Graph()
    graph.bind("sh", SH)

    def add_warning(message, condition):
        # SHACL severity belongs to the NodeShape.
        # Each warning constraint needs its own shape.
        shape = BNode()
        graph.add((shape, RDF.type, SH.NodeShape))
        graph.add((
            shape, SH.targetClass, URIRef(event_class_iri)
        ))
        graph.add((shape, SH.severity, SH.Warning))

        rule = BNode()
        graph.add((shape, SH.sparql, rule))
        graph.add((rule, SH.message, Literal(message)))

        query = f"""
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
SELECT $this
WHERE {{
    {condition}
}}
"""
        graph.add((rule, SH.select, Literal(query)))

    def has_date_of_type(types):
        filters = ", ".join(f"xsd:{t}" for t in types)

        return f"""
        {{
            $this <{start_date_iri}> ?date .
            FILTER (DATATYPE(?date) IN ({filters}))
        }}
        UNION
        {{
            $this <{end_date_iri}> ?date .
            FILTER (DATATYPE(?date) IN ({filters}))
        }}
        """

    for precision, datatypes in (
        ("day", ("date", "dateTime")),
        ("month", ("gYearMonth",)),
        ("year", ("gYear",)),
    ):
        condition = f"""
$this <{precision_iri}> "{precision}" .
FILTER NOT EXISTS {{
    {has_date_of_type(datatypes)}
}}
"""
        add_warning(
            f"datePrecision '{precision}' has no "
            "matching structured date datatype.",
            condition,
        )

    add_warning(
        "datePrecision 'range' requires both "
        "dateEarliest and dateLatest.",
        f"""
$this <{precision_iri}> "range" .
FILTER (
    NOT EXISTS {{
        $this <{earliest_iri}> ?earliest .
    }}
    ||
    NOT EXISTS {{
        $this <{latest_iri}> ?latest .
    }}
)
""",
    )

    return graph
