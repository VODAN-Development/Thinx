"""D-T2: backend contract for researcher-first mapping."""

import os

from dt2_schema_draft import DRAFT_CDM_SCHEMA
from dt2_mandatory_mapping import (
    RESERVED_TARGETS,
    validate_mandatory_mapping,
    merge_ai_mapping,
)


def build_mapping_plan(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid mapping request.")

    columns = data.get("columns")

    if not columns:
        raise ValueError("Source columns are required.")

    mode = os.getenv("DT2_MANDATORY_MODE", "strict")
    interviewee_policy = os.getenv("DT2_REQUIRE_INTERVIEWEE", "0")

    if interviewee_policy not in ("0", "1"):
        raise ValueError("Invalid server interviewee policy.")

    plan = validate_mandatory_mapping(
        decisions=data.get("mandatory_decisions"),
        source_columns=columns,
        researcher_approved=data.get("researcher_approved"),
        mode=mode,
        require_interviewee=interviewee_policy == "1",
        date_kind=data.get("date_kind", "unknown"),
        interview_date_approved=data.get("interview_date_approved"),
    )

    plan["source_columns"] = list(columns)
    plan["mandatory_mode"] = mode
    plan["require_interviewee"] = interviewee_policy == "1"
    return plan


def schema_for_ai():
    """Only non-mandatory targets are available to the AI."""
    result = {}

    for entity, definition in DRAFT_CDM_SCHEMA.items():
        fields = [
            field for field in definition["fields"]
            if f"{entity}.{field['name']}" not in RESERVED_TARGETS
        ]

        if fields:
            result[entity] = {
                **definition,
                "fields": fields,
            }

    return result


def validate_reviewed_mapping(data):
    """Check that the final mapping preserves researcher decisions."""
    plan = build_mapping_plan(data)
    mapping = data.get("mapping")

    if not isinstance(mapping, dict):
        raise ValueError("A reviewed mapping is required.")

    for source, target in plan["fixed_mapping"].items():
        if mapping.get(source) != target:
            raise ValueError("A mandatory researcher decision was changed.")

    optional_mapping = {
        source: target
        for source, target in mapping.items()
        if source not in plan["fixed_mapping"]
    }

    merged = merge_ai_mapping(plan, optional_mapping)

    if merged != mapping:
        raise ValueError("Invalid final mapping.")

    return plan


def validate_source_columns(plan, actual_columns):
    """Reject stale headers and mappings that overwrite another column."""
    actual_columns = list(actual_columns)
    expected_columns = plan["source_columns"]

    if (
        len(actual_columns) != len(expected_columns)
        or set(actual_columns) != set(expected_columns)
    ):
        raise ValueError("Dataset columns changed. Review mappings again.")


def validate_rename(mapping, actual_columns):
    output_columns = [
        mapping.get(column) or column
        for column in actual_columns
    ]

    if len(output_columns) != len(set(output_columns)):
        raise ValueError("Mapping would overwrite an existing column.")
