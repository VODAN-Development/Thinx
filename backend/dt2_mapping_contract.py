"""D-T2: backend contract for researcher-first mapping."""

import os
# dsip_team begin: Suggestion helpers imports: name tokenizing and similarity for the one-to-one tie-break
import re
from difflib import SequenceMatcher
# dsip_team end: Suggestion helpers imports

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


# dsip_team begin: One-to-one AI suggestion: pairs the remaining source columns with still unused optional targets
# Schema for the AI cut down to the given targets
def _schema_with(targets):
    result = {}

    for entity, definition in schema_for_ai().items():
        fields = [
            field for field in definition["fields"]
            if f"{entity}.{field['name']}" in targets
        ]

        if fields:
            result[entity] = {**definition, "fields": fields}

    return result


# Offered target that an AI answer names, ignoring case and outer spaces
def _match_target(value, offered):
    if not isinstance(value, str):
        return None

    wanted = value.strip().lower()
    return next((t for t in offered if t.lower() == wanted), None)


# Lower-case words of a column or target name, CamelCase and separators split
def _words(name):
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return " ".join(re.findall(r"[a-z0-9]+", name.lower()))


# Name similarity in [0, 1] that decides which column keeps a contested target
def _name_fit(column, target):
    return SequenceMatcher(None, _words(column), _words(target)).ratio()


# Ask the AI in rounds; each target goes to one column at most and a bad answer is asked again or left unmapped
def suggest_optional_mapping(mapper, plan, model, rounds=3):
    ### Targets the ETL cannot ingest yet are never offered
    from thinx_rdf_generator import SUPPORTED_TARGETS

    taken = set(plan["fixed_mapping"].values())
    free = [
        target for target in (
            f"{entity}.{field['name']}"
            for entity, definition in schema_for_ai().items()
            for field in definition["fields"]
        )
        if target not in taken and target in SUPPORTED_TARGETS
    ]
    pending = list(plan["remaining_columns"])
    suggestions = {}
    notes = []

    for _ in range(rounds):
        if not pending or not free:
            break

        result = mapper.suggest_mapping(
            pending, _schema_with(free), model=model
        )
        answer = result.get("mapping") if isinstance(result, dict) else None

        if not isinstance(answer, dict):
            ### An unusable reply is asked again for the same columns
            continue

        claims = {}
        retry = set()

        for column in pending:
            if column not in answer:
                retry.add(column)
                continue

            if answer[column] is None:
                ### A null answer is the AI's decision that nothing fits
                suggestions[column] = None
                continue

            target = _match_target(answer[column], free)

            if target is None:
                ### Unknown, reserved or already used target
                retry.add(column)
                continue

            claims.setdefault(target, []).append(column)

        for target, columns in claims.items():
            ### max keeps the earliest column on equal similarity
            winner = max(columns, key=lambda c: _name_fit(c, target))
            suggestions[winner] = target
            free.remove(target)

            if len(columns) > 1:
                retry.update(c for c in columns if c != winner)
                notes.append(
                    f"AI suggested {target} for {', '.join(columns)}; "
                    f"kept for {winner}, the others were asked again."
                )

        pending = [c for c in plan["remaining_columns"] if c in retry]

    for column in pending:
        suggestions[column] = None

    if pending:
        notes.append(
            "No unique unused target was found for "
            f"{', '.join(pending)}; left unmapped for review."
        )

    return suggestions, notes
# dsip_team end: One-to-one AI suggestion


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
