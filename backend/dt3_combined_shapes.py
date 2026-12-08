"""Combine D-T3 SHACL profiles without modifying source files.

Includes existing baseline shapes plus:
- Actor encryption and HMAC identifiers
- Interview-place HMAC identifiers
- Dataset-version consent
- Flexible dates
- Chronological date ranges
- Date precision consistency

Does not upload or change RDF data.
"""

from pathlib import Path

from rdflib import Graph
from rdflib.namespace import RDF, SH

from dt3_security_shapes import build_actor_security_shapes
from dt3_interview_place_shapes import (
    build_interview_place_iri_shape,
)
from dt3_consent_shapes import build_dataset_consent_shapes
from dt3_flexible_date_shapes import build_flexible_date_shapes
from dt3_date_range_order_shapes import build_date_range_order_shapes
from dt3_date_precision_shapes import build_date_precision_shapes


REQUIRED_CONFIG = (
    "actor_class",
    "actor_sensitive_properties",
    "interview_place_property",
    "dataset_version_class",
    "consent_class",
    "under_consent_property",
    "data_owner_property",
    "purpose_property",
    "restriction_property",
    "event_class",
    "start_date_property",
    "end_date_property",
    "raw_date_property",
    "earliest_property",
    "latest_property",
    "date_precision_property",
)


def build_combined_shapes(config, baseline_shapes_file):
    """Build one SHACL graph from baseline and D-T3 additions."""

    if not isinstance(config, dict):
        raise TypeError("Expected a configuration dictionary.")

    missing = [key for key in REQUIRED_CONFIG if key not in config]
    if missing:
        raise ValueError(
            "Missing configuration keys: " + ", ".join(missing)
        )

    baseline = Path(baseline_shapes_file)

    if not baseline.is_file():
        raise ValueError(
            "Existing SHACL baseline file is required."
        )

    graph = Graph()
    graph.parse(str(baseline), format="turtle")

    if not (
        any(graph.subjects(RDF.type, SH.NodeShape))
        or any(graph.subjects(RDF.type, SH.PropertyShape))
    ):
        raise ValueError(
            "Baseline does not contain SHACL shapes."
        )

    additions = [
        build_actor_security_shapes(
            config["actor_class"],
            config["actor_sensitive_properties"],
        ),
        build_interview_place_iri_shape(
            config["interview_place_property"],
        ),
        build_dataset_consent_shapes(
            dataset_version_class_iri=config["dataset_version_class"],
            consent_class_iri=config["consent_class"],
            under_consent_iri=config["under_consent_property"],
            data_owner_iri=config["data_owner_property"],
            purpose_iri=config["purpose_property"],
            restriction_iri=config["restriction_property"],
        ),
        build_flexible_date_shapes(
            event_class_iri=config["event_class"],
            start_date_iri=config["start_date_property"],
            end_date_iri=config["end_date_property"],
            raw_date_iri=config["raw_date_property"],
            earliest_iri=config["earliest_property"],
            latest_iri=config["latest_property"],
            precision_iri=config["date_precision_property"],
        ),
        build_date_range_order_shapes(
            event_class_iri=config["event_class"],
            earliest_iri=config["earliest_property"],
            latest_iri=config["latest_property"],
        ),
        build_date_precision_shapes(
            event_class_iri=config["event_class"],
            precision_iri=config["date_precision_property"],
            start_date_iri=config["start_date_property"],
            end_date_iri=config["end_date_property"],
            earliest_iri=config["earliest_property"],
            latest_iri=config["latest_property"],
        ),
    ]

    for addition in additions:
        graph += addition

    return graph
