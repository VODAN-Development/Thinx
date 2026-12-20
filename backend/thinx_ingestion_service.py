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
    value_review_required=False,
    value_decision_record_id=None,
    value_review_directory=None,
    review_connection_id=None,
):
    # A verified upload removes the workspace source.
    # A subsequent request without a source is a client error.
    try:
        approved = load_approved_pipeline_input(
            workspace,
            decision_record_id,
            researcher_id,
        )
    except FileNotFoundError as exc:
        raise ValueError(
            "Approved source dataset is unavailable."
        ) from exc

    if approved["source_sha256"] != expected_source_sha256:
        raise ValueError(
            "Dataset does not match ingestion manifest."
        )

    if not value_review_required and any(
        "Attribute.type" in row for row in approved["rows"]
    ):
        raise ValueError(
            "Incident characteristics require enabled value review."
        )

    accepted_values = {}

    if value_review_required:
        from dt2_value_decisions import load_accepted_decisions

        if not value_decision_record_id:
            raise ValueError("Approved value review is required.")

        accepted_values = load_accepted_decisions(
            value_review_directory,
            approved,
            {
                "dataset_scope": dataset_scope,
                "version_uri": version_uri,
                "connection_id": review_connection_id,
            },
            value_decision_record_id,
        )

    elif value_decision_record_id is not None:
        raise ValueError("Value review is not enabled for this version.")

    bundle, shapes = load_semantic_profile()

    generated = generate_rdf(
        approved,
        bundle,
        metadata_graph,
        base_uri=base_uri,
        dataset_scope=dataset_scope,
        version_uri=version_uri,
        accepted_values=accepted_values,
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
        "value_decision_record_id": value_decision_record_id,
        "accepted_value_count": len(accepted_values),
    })

    return result
