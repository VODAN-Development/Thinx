"""D-T3 SHACL shapes for flexible and approximate dates.

Based on dsip_team's date-handling decision.

- Supports date, dateTime, gYearMonth and gYear.
- Preserves free text in a separate raw property.
- Unparsed raw dates generate a Warning, not a Violation.
- Date precision uses day/month/year/range.

All RDF property IRIs are configurable.
No parsing, encryption, network access or upload.
"""

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import RDF, SH, XSD


DATE_TYPES = (
    XSD.date,
    XSD.dateTime,
    XSD.gYearMonth,
    XSD.gYear,
)

PRECISION_VALUES = (
    "day",
    "month",
    "year",
    "range",
)


def build_flexible_date_shapes(
    event_class_iri,
    start_date_iri,
    end_date_iri,
    raw_date_iri,
    earliest_iri,
    latest_iri,
    precision_iri,
):
    iris = [
        event_class_iri,
        start_date_iri,
        end_date_iri,
        raw_date_iri,
        earliest_iri,
        latest_iri,
        precision_iri,
    ]

    for iri in iris:
        if (
            not isinstance(iri, str)
            or not iri.startswith(("http://", "https://"))
            or any(char.isspace() for char in iri)
        ):
            raise ValueError(
                "All class and property IRIs must be absolute."
            )

    graph = Graph()
    graph.bind("sh", SH)

    event_shape = BNode()
    graph.add((event_shape, RDF.type, SH.NodeShape))
    graph.add((
        event_shape,
        SH.targetClass,
        URIRef(event_class_iri),
    ))

    def property_shape(path):
        rule = BNode()
        graph.add((event_shape, SH.property, rule))
        graph.add((rule, SH.path, URIRef(path)))
        return rule

    def datatype_options(rule, datatypes):
        options = []

        for datatype in datatypes:
            option = BNode()
            graph.add((option, SH.datatype, datatype))
            options.append(option)

        head = BNode()
        Collection(graph, head, options)
        graph.add((rule, SH["or"], head))

    # Structured event dates.
    for date_iri in (start_date_iri, end_date_iri):
        rule = property_shape(date_iri)
        datatype_options(rule, DATE_TYPES)
        graph.add((rule, SH.severity, SH.Violation))

    # Approximate date boundaries.
    for boundary_iri in (earliest_iri, latest_iri):
        rule = property_shape(boundary_iri)
        datatype_options(rule, DATE_TYPES)
        graph.add((rule, SH.severity, SH.Violation))

    # Preserve the original source text.
    raw_rule = property_shape(raw_date_iri)
    graph.add((raw_rule, SH.datatype, XSD.string))

    # Controlled date precision values.
    precision_rule = property_shape(precision_iri)
    precision_head = BNode()

    Collection(
        graph,
        precision_head,
        [Literal(value) for value in PRECISION_VALUES],
    )

    graph.add((precision_rule, SH["in"], precision_head))
    graph.add((
        precision_rule,
        SH.maxCount,
        Literal(1),
    ))

    # Raw date with no parsed representation:
    # report Warning instead of blocking the upload.
    warning_shape = BNode()

    graph.add((
        warning_shape,
        RDF.type,
        SH.NodeShape,
    ))
    graph.add((
        warning_shape,
        SH.targetSubjectsOf,
        URIRef(raw_date_iri),
    ))
    graph.add((
        warning_shape,
        SH.severity,
        SH.Warning,
    ))
    graph.add((
        warning_shape,
        SH.message,
        Literal(
            "Raw date has no structured representation. "
            "Review unparsed date in the run report."
        ),
    ))

    alternatives = []

    for date_iri in (
        start_date_iri,
        end_date_iri,
        earliest_iri,
        latest_iri,
    ):
        option = BNode()
        required_property = BNode()

        graph.add((
            option,
            SH.property,
            required_property,
        ))
        graph.add((
            required_property,
            SH.path,
            URIRef(date_iri),
        ))
        graph.add((
            required_property,
            SH.minCount,
            Literal(1),
        ))

        alternatives.append(option)

    warning_head = BNode()
    Collection(graph, warning_head, alternatives)
    graph.add((
        warning_shape,
        SH["or"],
        warning_head,
    ))

    return graph
