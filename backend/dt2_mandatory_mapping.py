"""D-T2: researcher-controlled mandatory mapping policy."""

MANDATORY_TARGETS = {
    "incident_date": {"TraffickingEvent.date"},
    "incident_location": {"Location.name"},
    "trafficker": {"Agent.name", "Agent.alias", "Agent.id"},
    "interviewee_number": {"Interviewee.id"},
}

RESERVED_TARGETS = set().union(*MANDATORY_TARGETS.values())
RESERVED_TARGETS.add("TraffickingEvent.date_kind")


def validate_mandatory_mapping(
    decisions,
    source_columns,
    researcher_approved=False,
    mode="strict",
    require_interviewee=False,
    date_kind="unknown",
    interview_date_approved=False,
):
    """Validate fixed researcher decisions before AI mapping."""

    if researcher_approved is not True:
        raise ValueError("Researcher approval is required.")

    if mode not in ("strict", "marked"):
        raise ValueError("Invalid mandatory mapping policy.")

    if not isinstance(require_interviewee, bool):
        raise ValueError("Invalid interviewee policy.")

    if not isinstance(decisions, dict):
        raise ValueError("Mandatory decisions must be a dictionary.")

    if set(decisions) != set(MANDATORY_TARGETS):
        raise ValueError("An explicit decision is required for every concept.")

    if not isinstance(source_columns, (list, tuple)):
        raise ValueError("Invalid source columns.")

    if any(not isinstance(c, str) or not c.strip()
           for c in source_columns):
        raise ValueError("Invalid source column.")

    if len(source_columns) != len(set(source_columns)):
        raise ValueError("Duplicate source column names.")

    if date_kind not in ("event", "interview", "unknown"):
        raise ValueError("Invalid date kind.")

    fixed_mapping = {}
    missing = []
    warnings = []

    for concept, allowed_targets in MANDATORY_TARGETS.items():
        decision = decisions[concept]

        if decision is None:
            missing.append(concept)

            required = (
                require_interviewee
                if concept == "interviewee_number"
                else mode == "strict"
            )

            if required:
                raise ValueError(f"Mandatory concept missing: {concept}")

            warnings.append(f"Not provided: {concept}")
            continue

        if not isinstance(decision, dict):
            raise ValueError(f"Invalid decision: {concept}")

        source = decision.get("source")
        target = decision.get("target")

        if not isinstance(source, str) or source not in source_columns:
            raise ValueError(f"Invalid source: {concept}")

        if not isinstance(target, str) or target not in allowed_targets:
            raise ValueError(f"Invalid target: {concept}")

        if source in fixed_mapping:
            raise ValueError("A source column cannot serve two mandatory concepts.")

        fixed_mapping[source] = target

    if decisions["incident_date"] is None:
        if date_kind != "unknown":
            raise ValueError("Date kind requires a mapped date.")
    elif date_kind == "unknown":
        raise ValueError("Mapped date requires explicit date semantics.")

    if date_kind == "interview" and interview_date_approved is not True:
        raise ValueError("Interview-date stand-in requires explicit approval.")

    return {
        "fixed_mapping": fixed_mapping,
        "missing_concepts": missing,
        "warnings": warnings,
        "remaining_columns": [
            c for c in source_columns if c not in fixed_mapping
        ],
        "date_kind": date_kind,
        "interview_date_approved": (
            date_kind == "interview"
            and interview_date_approved is True
        ),
    }


def merge_ai_mapping(plan, ai_mapping):
    """Merge AI suggestions without overriding researcher decisions."""

    from dt2_schema_draft import DRAFT_CDM_SCHEMA

    if not isinstance(ai_mapping, dict):
        raise ValueError("Invalid AI mapping.")

    merged = dict(plan["fixed_mapping"])

    allowed_targets = {
        f"{entity}.{field['name']}"
        for entity, definition in DRAFT_CDM_SCHEMA.items()
        for field in definition["fields"]
    }

    used_targets = set(merged.values())

    for source, target in ai_mapping.items():
        if source not in plan["remaining_columns"]:
            raise ValueError("AI attempted to modify a fixed or unknown source.")

        if target is None:
            merged[source] = None
            continue

        if not isinstance(target, str) or target not in allowed_targets:
            raise ValueError("AI returned an invalid target.")

        if target in RESERVED_TARGETS:
            raise ValueError("AI attempted to assign a reserved target.")

        if target in used_targets:
            raise ValueError("AI returned a duplicate target.")

        merged[source] = target
        used_targets.add(target)

    return merged
