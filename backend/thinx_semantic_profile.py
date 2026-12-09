"""Shared configuration for Thinx semantic validation.

HDS terms are taken from the pinned official CDM.
Thinx-specific terms are local integration mappings.
"""

from pathlib import Path

from rdflib import Graph, Namespace
from rdflib.namespace import DCTERMS, FOAF

from hds_cdm_loader import load_hds_cdm, DEFAULT_BUNDLE
from dt3_full_profile import build_full_dt3_profile
from dt3_consent_owner_shapes import build_consent_owner_link_shape


ROOT = DEFAULT_BUNDLE.parents[1]

HDS = Namespace(
    "https://vodan-development.github.io/"
    "HDS-Centralized-Common-Data-Model/hds-cdm.ttl#"
)

THINX = Namespace("https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#")
SCHEMA = Namespace("http://schema.org/")
DPV = Namespace("https://w3id.org/dpv#")
PROV = Namespace("http://www.w3.org/ns/prov#")
DCAT = Namespace("http://www.w3.org/ns/dcat#")

COERCION = Namespace("https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#coercion/")


PROFILE_CONFIG = {
    "actor_class": str(THINX.Trafficker),

    "actor_sensitive_properties": [
        str(FOAF.name),
        str(HDS.alias),
        str(THINX.traffickerRaw),
    ],

    "interview_place_property": str(THINX.interviewPlace),

    "dataset_version_class": str(THINX.DatasetVersion),

    "consent_class": str(DPV.Consent),
    "under_consent_property": str(THINX.underConsent),
    "data_owner_property": str(THINX.dataOwner),
    "purpose_property": str(DPV.hasPurpose),
    "restriction_property": str(THINX.restriction),

    "event_class": str(HDS.Incident),

    # Shared HDS temporal model with partial date support.
    "start_date_property": str(SCHEMA.startDate),
    "end_date_property": str(SCHEMA.endDate),
    "raw_date_property": str(THINX.rawDate),
    "earliest_property": str(THINX.earliestDate),
    "latest_property": str(THINX.latestDate),
    "date_precision_property": str(THINX.datePrecision),
}


def load_semantic_profile(bundle_dir=None):
    """Load verified ontology and all validation profiles."""

    bundle = load_hds_cdm(bundle_dir)

    combined = Graph()
    combined += bundle.shapes

    combined += build_full_dt3_profile(
        PROFILE_CONFIG,
        ROOT / "backend" / "dt3_on_top_vocab_reference.json",
        thinx_namespace=str(THINX),
        coercion_concept_namespace=str(COERCION),
        hds_namespace=str(HDS),
        hdsdom_namespace=str(HDS),
    )

    combined.parse(
        ROOT / "ontology" / "thinx-sensitivity-shapes.ttl",
        format="turtle",
    )

    combined += build_consent_owner_link_shape(
        dataset_version_class=str(THINX.DatasetVersion),
        under_consent_property=str(THINX.underConsent),
        data_owner_property=str(THINX.dataOwner),
    )

    return bundle, combined


def required_classes(
    mandatory_mode="strict",
    missing_concepts=(),
):
    """Required RDF targets for this validation run."""

    if mandatory_mode not in ("strict", "marked"):
        raise ValueError("Invalid mandatory policy.")

    required = [
        str(HDS.Incident),
        str(THINX.DatasetVersion),
    ]

    if (
        mandatory_mode == "strict"
        or "trafficker" not in missing_concepts
    ):
        required.append(str(THINX.Trafficker))
        required.append(str(HDS.Actor))
        required.append(str(HDS.Person))

    if (
        mandatory_mode == "strict"
        or "incident_location" not in missing_concepts
    ):
        required.append(str(DCTERMS.Location))
        required.append(str(HDS.LocationAssertion))

    return required
