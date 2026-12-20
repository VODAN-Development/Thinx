"""D-T2 to ETL: consume an approved, dataset-bound mapping."""

import json
from uuid import UUID

import dt2_mapping_record
from dt2_approval import read_source_snapshot


def load_approved_pipeline_input(
    workspace,
    decision_record_id,
    researcher_id,
):
    try:
        if str(UUID(decision_record_id)) != decision_record_id:
            raise ValueError()
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid mapping decision record ID.") from exc

    record_path = (
        dt2_mapping_record.RUNS_DIR
        / f"{decision_record_id}.json"
    )

    if not record_path.is_file():
        raise ValueError("Mapping decision record not found.")

    record = json.loads(
        record_path.read_text(encoding="utf-8")
    )

    if (
        record.get("record_id") != decision_record_id
        or record.get("researcher_approved") is not True
        or record.get("status") != "mapping_applied"
    ):
        raise ValueError("Mapping decision is not approved.")

    context = record.get("approval_context")

    if not isinstance(context, dict):
        raise ValueError("Dataset-bound approval is required.")

    if context.get("researcher_id") != str(researcher_id):
        raise ValueError("Mapping belongs to another researcher.")

    snapshot = read_source_snapshot(workspace)

    if snapshot["path"].name != record.get("source_file"):
        raise ValueError("Dataset does not match mapping record.")

    if snapshot["sha256"] != context.get("mapped_sha256"):
        raise ValueError("Mapped dataset changed. Review mappings again.")

    mapping = record.get("mapping")

    if not isinstance(mapping, dict) or not mapping:
        raise ValueError("Approved mapping is missing.")

    if any(not isinstance(v, str) or not v for v in mapping.values()):
        raise ValueError("Invalid approved mapping target.")

    targets = set(mapping.values())

    if len(targets) != len(mapping):
        raise ValueError("Duplicate approved mapping targets.")

    if not targets.issubset(snapshot["columns"]):
        raise ValueError("Approved targets missing from mapped dataset.")

    fixed = context.get("fixed_mapping", {})

    if any(mapping.get(k) != v for k, v in fixed.items()):
        raise ValueError("Mandatory mapping record is inconsistent.")

    document = snapshot["document"]

    if snapshot["path"].suffix.lower() == ".xlsx":
        sheet = document.worksheets[0]

        rows = [
            dict(zip(snapshot["columns"], values))
            for values in sheet.iter_rows(
                min_row=2,
                max_col=len(snapshot["columns"]),
                values_only=True,
            )
        ]
    else:
        rows = document

    # Ali begin: Empty rows at the end: formatted but empty spreadsheet rows are no records
    from thinx_rdf_generator import missing

    last = max((i for i, row in enumerate(rows, start=1) if not all(map(missing, row.values()))), default=0)
    rows = rows[:last]
    # Ali end: Empty rows at the end

    if not rows:
        raise ValueError("Dataset contains no records.")

    # Only explicitly mapped fields may enter semantic processing.
    approved_rows = [
        {
            target: row[target]
            for target in targets
        }
        for row in rows
    ]

    # Ali begin: Extra columns: unmapped columns go on under the extra prefix, stored only as encrypted extra fields
    from thinx_rdf_generator import EXTRA_PREFIX

    extra_columns = [c for c in snapshot["columns"] if c not in targets]

    for approved_row, row in zip(approved_rows, rows):
        approved_row.update({
            EXTRA_PREFIX + column: row.get(column)
            for column in extra_columns
        })
    # Ali end: Extra columns

    return {
        "decision_record_id": decision_record_id,
        "researcher_id": str(researcher_id),
        "source_sha256": context["source_sha256"],
        "mapped_sha256": snapshot["sha256"],
        "mapping": mapping,
        "date_kind": record["date_kind"],
        "interview_date_approved": record["interview_date_approved"],
        "mandatory_mode": context["mandatory_mode"],
        "require_interviewee": context["require_interviewee"],
        "missing_concepts": context["missing_concepts"],
        "fixed_mapping": fixed,
        "rows": approved_rows,
    }
