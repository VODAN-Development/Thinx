"""D-T3: secure named graph preparation and pre-upload gate."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

from rdflib import Dataset, Graph, URIRef, Namespace
from rdflib.namespace import RDF

from sensitivity import Classification

from thinx_semantic_profile import (
    HDS, THINX, DPV, SCHEMA, required_classes, ROOT,
)

from thinx_rdf_generator import resource_base
from dt3_immutable_upload import upload_validated_bytes


PD = Namespace("https://w3id.org/dpv/pd#")


def load_classification():
    rules = Classification.load(ROOT / "ontology" / "thinx-sensitivity.ttl")

    # Local integration policy: unparsed dates may contain
    # sensitive free text and must remain protected.
    graph = rules.graph

    graph.add((
        THINX.rawDate,
        THINX.sensitivityLevel,
        THINX.HighlySensitive,
    ))

    graph.add((
        THINX.rawDate,
        THINX.protection,
        DPV.Encryption,
    ))

    graph.add((
        THINX.rawDate,
        THINX.personalDataCategory,
        PD.Identifying,
    ))

    # Shared CDM characteristic links receive the same
    # protection as the existing Thinx coercion property.
    for predicate in (
        THINX.sensitivityLevel,
        THINX.personalDataCategory,
        THINX.protection,
    ):
        for value in list(graph.objects(THINX.coercion, predicate)):
            graph.add((
                HDS.incidentCharacteristic,
                predicate,
                value,
            ))

    raw_property = THINX.rawIncidentCharacteristic

    graph.add((
        raw_property,
        THINX.sensitivityLevel,
        THINX.HighlySensitive,
    ))

    graph.add((
        raw_property,
        THINX.protection,
        DPV.Encryption,
    ))

    for category in list(
        graph.objects(
            THINX.coercion,
            THINX.personalDataCategory,
        )
    ):
        graph.add((
            raw_property,
            THINX.personalDataCategory,
            category,
        ))

    return Classification(graph)


def prepare_named_graphs(graph, version_uri):
    """Split RDF using the existing DPV sensitivity rules."""

    resource_base(str(version_uri))

    version = URIRef(version_uri)

    if (
        version, RDF.type, THINX.DatasetVersion
    ) not in graph:
        raise ValueError("Dataset version not found in RDF.")

    rules = load_classification()

    if rules.check_protection(graph):
        raise ValueError(
            "Unprotected sensitive RDF values. Upload blocked."
        )

    quads = rules.split(graph, version)

    quads += rules.describe_restricted(version)

    dataset = Dataset()

    for quad in quads:
        dataset.add(quad)

    return dataset


def validated_named_graph_upload(
    graph,
    shapes,
    upload_bytes_function,
    *,
    version_uri,
    mandatory_mode="strict",
):
    """Validate the union of the exact N-Quads upload snapshot."""

    if not callable(upload_bytes_function):
        raise TypeError("Upload callback must be callable.")

    dataset = prepare_named_graphs(graph, version_uri)

    payload = dataset.serialize(
        format="nquads", encoding="utf-8"
    )

    # Reparse the actual upload bytes before validating.
    frozen = Dataset()
    frozen.parse(data=payload, format="nquads")

    rules = load_classification()

    version = URIRef(version_uri)
    restricted = rules.restricted_graph(version)

    union = Graph()

    counts = {
        "version_graph_triples": 0,
        "restricted_graph_triples": 0,
    }

    # dsip_team begin: Sensitive categories: same subject rule as in the split
    sensitive = rules.sensitive_subjects(
        (s, p, o) for s, p, o, _ in frozen.quads((None, None, None, None))
    )
    # dsip_team end: Sensitive categories

    for s, p, o, context in frozen.quads(
        (None, None, None, None)
    ):
        # dsip_team begin: Sensitive categories: expected graph per triple, category-restricted subjects included
        expected = rules.graph_for(s, p, version, sensitive)
        # dsip_team end: Sensitive categories

        if context != expected:
            raise ValueError(
                "Invalid sensitive graph placement."
            )

        if context == restricted:
            counts["restricted_graph_triples"] += 1
        else:
            counts["version_graph_triples"] += 1

        union.add((s, p, o))

    if rules.check_protection(union):
        raise ValueError("Sensitive value protection failed.")

    # Row-level mandatory checks are performed by the generator.
    # Here we ensure that required SHACL classes are evaluated.
    missing_concepts = []

    if mandatory_mode == "marked":
        if not any(
            union.subjects(RDF.type, THINX.Trafficker)
        ):
            missing_concepts.append("trafficker")

        incidents = list(
            union.subjects(RDF.type, HDS.Incident)
        )

        if not any(
            union.value(event, SCHEMA.location)
            for event in incidents
        ):
            missing_concepts.append("incident_location")

    required = required_classes(
        mandatory_mode=mandatory_mode,
        missing_concepts=missing_concepts,
    )

    with TemporaryDirectory(
        prefix="thinx_named_graph_validation_"
    ) as folder:
        data_file = Path(folder) / "data.ttl"
        shapes_file = Path(folder) / "shapes.ttl"

        union.serialize(
            destination=data_file,
            format="turtle",
        )

        shapes.serialize(
            destination=shapes_file,
            format="turtle",
        )

        def upload_original_snapshot(validated_union_bytes):
            # Upload the immutable N-Quads snapshot whose
            # semantic union and graph placement were validated.
            return upload_bytes_function(payload)

        result = upload_validated_bytes(
            data_file,
            shapes_file,
            upload_original_snapshot,
            required_class_iris=required,
        )

    result["named_graph_counts"] = counts

    result["payload_sha256"] = hashlib.sha256(
        payload
    ).hexdigest()

    return result
