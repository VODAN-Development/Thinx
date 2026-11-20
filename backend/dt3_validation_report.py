"""D-T3 researcher-readable SHACL validation report.

Converts validator output into structured feedback.
Does not change validation rules or upload behavior.
"""


def _short_name(value):
    """Make an RDF property URI easier to read."""
    text = str(value or "")

    if "#" in text:
        return text.rsplit("#", 1)[-1]

    if "/" in text:
        return text.rstrip("/").rsplit("/", 1)[-1]

    return text or "Not specified"


def build_researcher_report(validation_result, coverage_result=None):
    """Create a structured report from SHACL results."""

    if not isinstance(validation_result, dict):
        raise TypeError("Expected a validation result dictionary.")

    issues = validation_result.get("issues") or []

    counts = {
        "Violation": 0,
        "Warning": 0,
        "Info": 0,
    }

    reported_issues = []

    for issue in issues:
        severity_uri = str(issue.get("severity") or "")
        severity = _short_name(severity_uri)

        if severity not in counts:
            severity = "Violation"

        counts[severity] += 1

        property_uri = str(issue.get("property") or "")

        reported_issues.append({
            "severity": severity,
            "record": str(
                issue.get("focus_node") or "Not specified"
            ),
            "field": _short_name(property_uri),
            "property_uri": property_uri,
            "value": str(issue["value"]) if issue.get("value") is not None else "",
            "message": str(
                issue.get("message") or "Validation issue"
            ),
        })

    error = validation_result.get("error")

    blocked = (
        validation_result.get("conforms") is not True
        or bool(error)
        or counts["Violation"] > 0
    )

    if blocked:
        status = "blocked"
        summary = "RDF validation failed. Upload must be blocked."
    elif counts["Warning"] > 0:
        status = "passed_with_warnings"
        summary = (
            "RDF passed blocking checks. "
            "Some values should be reviewed."
        )
    else:
        status = "passed"
        summary = "RDF passed SHACL validation."

    report = {
        "status": status,
        "can_upload": not blocked,
        "summary": summary,
        "counts": counts,
        "issues": reported_issues,
        "technical_error": error,
    }

    if coverage_result is not None:
        if not isinstance(coverage_result, dict):
            raise TypeError("Expected a target coverage dictionary.")

        report["target_coverage"] = {
            "evaluated_shapes": coverage_result.get(
                "evaluated_shapes", 0
            ),
            "not_evaluated_shapes": coverage_result.get(
                "not_evaluated_shapes", 0
            ),
            "details": coverage_result.get("details", []),
            "note": coverage_result.get(
                "note",
                "Diagnostic target matching only."
            ),
        }

    return report
