"""D-T3 vocabulary baseline from existing tested mappings.

Includes five vocabulary schemes:
- Actor type (literal)
- Date kind (literal)
- Location level (literal)
- Incident domain (IRI)
- Coercion experienced and witnessed (IRI)

The RDF representation is provisional until the
final ontology and R2RML mapping are agreed.

No RDF upload or network access.
"""

from pathlib import Path

from rdflib import Graph

from dt3_vocabulary_shapes import (
    build_literal_vocabulary_shapes,
)
from dt3_iri_vocabulary_shapes import (
    build_iri_vocabulary_shapes,
)


ACTOR_SCHEME = "Actor type (hds:actorType values)"
DATE_SCHEME = "Date kind (thinx:dateKind values)"
LOCATION_SCHEME = "Location level (thinx:locationLevel values)"
DOMAIN_SCHEME = "Incident domain (hdsdom, Liam)"
COERCION_SCHEME = "Coercion type (thinx)"


def build_vocabulary_baseline(
    vocabulary_file,
    *,
    thinx_namespace,
    coercion_concept_namespace,
    hds_namespace,
    hdsdom_namespace,
):
    """Generate vocabulary shapes using tested property mappings."""

    source = Path(vocabulary_file)

    if not source.is_file():
        raise ValueError("Vocabulary reference JSON not found.")

    namespaces = {
        "thinx": thinx_namespace,
        "coercion concepts": coercion_concept_namespace,
        "hds": hds_namespace,
        "hdsdom": hdsdom_namespace,
    }

    for name, value in namespaces.items():
        if (
            not isinstance(value, str)
            or not value.startswith(("http://", "https://"))
            or not value.endswith(("#", "/"))
            or any(char.isspace() for char in value)
        ):
            raise ValueError(
                f"Invalid {name} namespace."
            )

    graph = Graph()

    # Literal vocabulary rules from existing tests.
    graph += build_literal_vocabulary_shapes(
        source,
        {
            ACTOR_SCHEME: hds_namespace + "actorType",
            DATE_SCHEME: thinx_namespace + "dateKind",
            LOCATION_SCHEME: thinx_namespace + "locationLevel",
        },
    )

    # Incident domains use concept IRIs.
    graph += build_iri_vocabulary_shapes(
        source,
        DOMAIN_SCHEME,
        hds_namespace + "incidentDomain",
        hdsdom_namespace,
    )

    # Experienced and witnessed coercion stay separate.
    for property_name in (
        "coercionExperienced",
        "coercionWitnessed",
    ):
        graph += build_iri_vocabulary_shapes(
            source,
            COERCION_SCHEME,
            thinx_namespace + property_name,
            coercion_concept_namespace,
        )

    return graph
