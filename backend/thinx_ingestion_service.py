"""Thinx semantic ingestion service.

Only approved dataset snapshots enter RDF generation.
Only validated RDF snapshots enter the upload transport.
"""

from dt2_pipeline_input import load_approved_pipeline_input

from thinx_semantic_profile import load_semantic_profile
from thinx_rdf_generator import generate_rdf

from thinx_named_graph_pipeline import (
    validated_named_graph_upload,
)

from thinx_allegrograph_transport import upload_nquads


def ingest_approved_dataset(
    workspace,
    decision_record_id,
    researcher_id,
    metadata_graph,
    connection,
    *,
    base_uri,
    dataset_scope,
    version_uri,
    expected_source_sha256,
):
    approved = load_approved_pipeline_input(
        workspace,
        decision_record_id,
        researcher_id,
    )

    if approved["source_sha256"] != expected_source_sha256:
        raise ValueError(
            "Dataset does not match ingestion manifest."
        )

    bundle, shapes = load_semantic_profile()

    generated = generate_rdf(
        approved,
        bundle,
        metadata_graph,
        base_uri=base_uri,
        dataset_scope=dataset_scope,
        version_uri=version_uri,
    )

    def upload(payload):
        return upload_nquads(
            payload,
            connection,
            version_uri=version_uri,
        )

    result = validated_named_graph_upload(
        generated["graph"],
        shapes,
        upload,
        version_uri=version_uri,
        mandatory_mode=approved["mandatory_mode"],
    )

    result.update({
        "decision_record_id": decision_record_id,
        "source_sha256": approved["source_sha256"],
        "mapped_sha256": approved["mapped_sha256"],
        "cdm_version": bundle.source_version,
        "cdm_commit": bundle.source_commit,
        "version_uri": str(version_uri),
        "processed_rows": generated["row_count"],
        "processing_warnings": generated["warnings"],
    })

    return result
