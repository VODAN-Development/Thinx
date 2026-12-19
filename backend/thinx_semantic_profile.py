"""Shared configuration for Thinx semantic validation.

HDS terms are taken from the pinned official CDM.
Thinx-specific terms are local integration mappings.
"""

from pathlib import Path

from rdflib import BNode, Graph, Literal, Namespace
from rdflib.collection import Collection
from rdflib.namespace import SH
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


def apply_actor_type_context(profile):
    """Preserve the local actor vocabulary with a VictimGroup exception."""

    rules = [
        rule
        for shape in profile.subjects(
            SH.targetSubjectsOf, HDS.actorType
        )
        for rule in profile.objects(shape, SH.property)
        if profile.value(rule, SH.path) == HDS.actorType
        and profile.value(rule, SH["in"]) is not None
    ]

    if len(rules) != 1:
        raise ValueError("Expected one local actor vocabulary rule.")

    rule = rules[0]
    head = profile.value(rule, SH["in"])
    allowed = list(Collection(profile, head))

    if not allowed or profile.value(rule, SH.severity) != SH.Warning:
        raise ValueError("Invalid actor vocabulary rule.")

    # Preserve every existing allowed RDF value.
    existing = " || ".join(
        "sameTerm(?value, " + value.n3() + ")"
        for value in allowed
    )

    # Only an explicitly typed VictimGroup may use "victim".
    # A trafficker cannot bypass the rule by acquiring that type.
    exception = (
        'sameTerm(?value, "victim")'
        + " && EXISTS { $this a " + HDS.VictimGroup.n3() + " . }"
        + " && NOT EXISTS { $this a " + THINX.Trafficker.n3() + " . }"
    )

    query = (
        "SELECT $this ?value ?path WHERE { "
        "$this $PATH ?value . "
        "BIND(" + HDS.actorType.n3() + " AS ?path) "
        "FILTER(!(" + existing + " || (" + exception + "))) "
        "}"
    )

    # Replace only the local property constraint.
    # Retain its target, warning severity and feedback message.
    profile.remove((rule, SH["in"], head))
    Collection(profile, head).clear()

    constraint = BNode()
    profile.add((rule, SH.sparql, constraint))
    profile.add((constraint, SH.select, Literal(query)))

    return profile


def load_semantic_profile(bundle_dir=None):
    """Load verified ontology and all validation profiles."""

    bundle = load_hds_cdm(bundle_dir)

    combined = Graph()
    combined += bundle.shapes

    local_profile = build_full_dt3_profile(
        PROFILE_CONFIG,
        ROOT / "backend" / "dt3_on_top_vocab_reference.json",
        thinx_namespace=str(THINX),
        coercion_concept_namespace=str(COERCION),
        hds_namespace=str(HDS),
        hdsdom_namespace=str(HDS),
    )

    combined += apply_actor_type_context(local_profile)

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
