"""D-T3 consent validation for dataset versions.

Requirements supplied by Emre:
- At most one Consent node per dataset version; a missing one gives a Warning.
- Exactly one data owner (prov:Agent).
- Missing purpose gives a Warning, not a Violation.
- Restriction is optional and refers to a DUO term.

Class and property URIs are configurable.
No database access, real data or uploads.
"""

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import RDF, SH


def build_dataset_consent_shapes(
    dataset_version_class_iri,
    consent_class_iri,
    under_consent_iri,
    data_owner_iri,
    purpose_iri,
    restriction_iri,
    owner_class_iri="http://www.w3.org/ns/prov#Agent",
    purpose_class_iri="https://w3id.org/dpv#Purpose",
):
    values = {
        "dataset version class": dataset_version_class_iri,
        "consent class": consent_class_iri,
        "consent property": under_consent_iri,
        "data owner property": data_owner_iri,
        "purpose property": purpose_iri,
        "restriction property": restriction_iri,
        "owner class": owner_class_iri,
        "purpose class": purpose_class_iri,
    }

    for name, value in values.items():
        if (
            not isinstance(value, str)
            or not value.startswith(("http://", "https://"))
            or any(c.isspace() for c in value)
        ):
            raise ValueError(
                f"{name} must be an absolute HTTP(S) IRI."
            )

    graph = Graph()
    graph.bind("sh", SH)

    shape = BNode()
    graph.add((shape, RDF.type, SH.NodeShape))
    graph.add((
        shape,
        SH.targetClass,
        URIRef(dataset_version_class_iri),
    ))

    def add_rule(
        property_iri,
        *,
        min_count=None,
        max_count=None,
        value_class=None,
        severity=SH.Violation,
        message,
    ):
        rule = BNode()
        graph.add((shape, SH.property, rule))
        graph.add((rule, SH.path, URIRef(property_iri)))
        graph.add((rule, SH.severity, severity))
        graph.add((rule, SH.message, Literal(message)))
        graph.add((
            rule,
            SH.nodeKind,
            SH.BlankNodeOrIRI,
        ))

        if min_count is not None:
            graph.add((
                rule, SH.minCount, Literal(min_count)
            ))

        if max_count is not None:
            graph.add((
                rule, SH.maxCount, Literal(max_count)
            ))

        if value_class is not None:
            graph.add((
                rule,
                SH["class"],
                URIRef(value_class),
            ))

    # Ali begin: Optional consent: a missing reference warns, a wrong or second one still blocks
    add_rule(
        under_consent_iri,
        max_count=1,
        value_class=consent_class_iri,
        message=(
            "Dataset version must have at most "
            "one Consent node."
        ),
    )

    add_rule(
        under_consent_iri,
        min_count=1,
        severity=SH.Warning,
        message="Dataset version has no consent reference.",
    )
    # Ali end: Optional consent

    add_rule(
        data_owner_iri,
        min_count=1,
        max_count=1,
        value_class=owner_class_iri,
        message=(
            "Dataset version must have exactly "
            "one data owner of type prov:Agent."
        ),
    )

    add_rule(
        purpose_iri,
        min_count=1,
        value_class=purpose_class_iri,
        severity=SH.Warning,
        message=(
            "Dataset version has no declared purpose "
            "or has an invalid purpose reference."
        ),
    )

    add_rule(
        restriction_iri,
        message=(
            "Restrictions must reference DUO "
            "concept resources, not literals."
        ),
    )

    return graph
