"""Dataset-bound and encrypted D-T2 value review records."""

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from data_protection import encrypt_value, decrypt_value
from dt2_value_review import collect_issues, validate_suggestion


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def binding(approved, context):
    return {
        "mapping_record_id": approved["decision_record_id"],
        "researcher_id": str(approved["researcher_id"]),
        "source_sha256": approved["source_sha256"],
        "mapped_sha256": approved["mapped_sha256"],
        "dataset_scope": context["dataset_scope"],
        "version_uri": context["version_uri"],
        "connection_id": context["connection_id"],
    }


def save_record(directory, record):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)

    record_id = str(uuid4())

    document = {
        **record,
        "record_id": record_id,
        "timestamp": timestamp(),
    }

    ciphertext = encrypt_value(
        json.dumps(document, ensure_ascii=True)
    )

    path = directory / f"{record_id}.json"

    with path.open("x", encoding="utf-8") as file:
        json.dump({"encrypted_record": ciphertext}, file)

    return record_id


def load_record(directory, record_id, record_type):
    try:
        if str(UUID(record_id)) != record_id:
            raise ValueError()
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid value review record ID.") from exc

    path = Path(directory) / f"{record_id}.json"

    if not path.is_file():
        raise ValueError("Value review record not found.")

    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))

        ciphertext = envelope["encrypted_record"]

        if not ciphertext.startswith("enc:v1:"):
            raise ValueError()

        record = json.loads(decrypt_value(ciphertext))

        if (
            record["record_id"] != record_id
            or record["type"] != record_type
        ):
            raise ValueError()

    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid protected review record.") from exc

    return record


def check_issues(approved, issues):
    expected = collect_issues(approved)

    stripped = [
        dict(issue, suggestion=None)
        for issue in issues
    ]

    if stripped != expected:
        raise ValueError("Review issues no longer match the dataset.")

    for issue in issues:
        suggestion = issue["suggestion"]

        if suggestion is not None:
            if validate_suggestion(issue, suggestion) != suggestion:
                raise ValueError("Invalid stored suggestion.")


def create_review(directory, approved, context, issues, model):
    check_issues(approved, issues)

    return save_record(directory, {
        "type": "value_review",
        "binding": binding(approved, context),
        "model": model,
        "issues": issues,
    })


def verify_binding(record, approved, context):
    if record["binding"] != binding(approved, context):
        raise ValueError(
            "Review belongs to another dataset, version or researcher."
        )


def resolve_decisions(issues, decisions):
    if not isinstance(decisions, list):
        raise ValueError("Individual decisions are required.")

    if len(decisions) != len(issues):
        raise ValueError("Every flagged value needs a decision.")

    by_id = {}

    for decision in decisions:
        if not isinstance(decision, dict):
            raise ValueError("Invalid review decision.")

        issue_id = decision.get("issue_id")

        if not isinstance(issue_id, str) or issue_id in by_id:
            raise ValueError("Invalid or duplicate review decision.")

        by_id[issue_id] = decision

    if set(by_id) != {issue["issue_id"] for issue in issues}:
        raise ValueError("Review decisions do not match flagged values.")

    resolved = []

    for issue in issues:
        decision = by_id[issue["issue_id"]]
        action = decision.get("action")
        supplied = decision.get("value")

        if action == "approve":
            if supplied is not None:
                raise ValueError("Approval cannot override a suggestion.")

            value = issue["suggestion"]

            if value is None:
                raise ValueError("No AI suggestion to approve.")

        elif action == "edit":
            value = supplied

        elif action == "reject":
            if supplied is not None:
                raise ValueError("Rejected values cannot be applied.")

            value = None

        else:
            raise ValueError("Unknown researcher decision.")

        if issue["kind"] == "missing" and action != "reject":
            raise ValueError("Missing information cannot be inferred.")

        if action != "reject":
            value = validate_suggestion(issue, value)

            if value is None:
                raise ValueError("Unsupported researcher correction.")

        resolved.append({
            **issue,
            "action": action,
            "accepted_value": value,
        })

    return resolved


def approve_review(
    directory, approved, context, review_id, decisions
):
    review = load_record(
        directory, review_id, "value_review"
    )

    verify_binding(review, approved, context)
    check_issues(approved, review["issues"])

    resolved = resolve_decisions(
        review["issues"], decisions
    )

    return save_record(directory, {
        "type": "value_decisions",
        "binding": review["binding"],
        "review_id": review_id,
        "model": review["model"],
        "decisions": resolved,
    })


def load_accepted_decisions(
    directory, approved, context, decision_id
):
    record = load_record(
        directory, decision_id, "value_decisions"
    )

    verify_binding(record, approved, context)

    review = load_record(
        directory, record["review_id"], "value_review"
    )

    verify_binding(review, approved, context)
    check_issues(approved, review["issues"])

    submitted = [
        {
            "issue_id": item["issue_id"],
            "action": item["action"],
            "value": (
                item["accepted_value"]
                if item["action"] == "edit"
                else None
            ),
        }
        for item in record["decisions"]
    ]

    resolved = resolve_decisions(
        review["issues"], submitted
    )

    if resolved != record["decisions"]:
        raise ValueError("Inconsistent stored review decisions.")

    return {
        item["issue_id"]: item["accepted_value"]
        for item in resolved
        if item["action"] != "reject"
    }
