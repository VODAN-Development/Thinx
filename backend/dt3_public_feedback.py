"""Safe researcher-facing feedback for semantic validation."""

THINX = "https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#"

HDS = (
    "https://vodan-development.github.io/"
    "HDS-Centralized-Common-Data-Model/hds-cdm.ttl#"
)

SCHEMA = "http://schema.org/"
DPV = "https://w3id.org/dpv#"
FOAF = "http://xmlns.com/foaf/0.1/"

FIELD_RULES = {
    THINX + "underConsent": (
        "CONSENT_INVALID",
        "Dataset consent",
        # Ali begin: Optional consent: the texts cover a missing consent, which now only warns
        "The consent reference is missing, repeated or invalid.",
        "Enter the consent reference in the dataset details if there is one.",
        # Ali end: Optional consent
    ),
    THINX + "dataOwner": (
        "DATA_OWNER_INVALID",
        "Data owner",
        "Exactly one valid data owner is required.",
        "Ask the administrator to review dataset ownership.",
    ),
    DPV + "hasPurpose": (
        "PURPOSE_REVIEW",
        "Research purpose",
        "The research purpose is missing or invalid.",
        "Review the dataset purpose metadata.",
    ),
    THINX + "restriction": (
        "RESTRICTION_INVALID",
        "Data restriction",
        "The restriction reference is invalid.",
        "Review the configured data-use restriction.",
    ),
    SCHEMA + "location": (
        "LOCATION_INVALID",
        "Incident location",
        "The location reference does not meet the semantic rules.",
        "Review the incident location mapping.",
    ),
    HDS + "involves": (
        "ACTOR_INVALID",
        "Trafficker",
        "The actor reference does not meet the semantic rules.",
        "Review the trafficker mapping.",
    ),
    HDS + "incidentDomain": (
        "DOMAIN_INVALID",
        "Incident domain",
        "The incident domain is not a valid controlled concept.",
        "Review the selected incident domain.",
    ),
    HDS + "actorType": (
        "ACTOR_TYPE_REVIEW",
        "Actor type",
        "The actor type requires vocabulary review.",
        "Check the approved actor vocabulary.",
    ),
    THINX + "dateKind": (
        "DATE_KIND_INVALID",
        "Date category",
        "The date category does not meet the semantic rules.",
        "Distinguish incident dates from interview dates.",
    ),
    THINX + "datePrecision": (
        "DATE_PRECISION_INVALID",
        "Date precision",
        "The recorded date precision is invalid.",
        "Review whether the date represents a day, month, year or range.",
    ),
}

for property_name in (
    "eventDate",
    "eventEndDate",
    "interviewDate",
    "earliestDate",
    "latestDate",
    "rawDate",
):
    FIELD_RULES[THINX + property_name] = (
        "DATE_REVIEW",
        "Date",
        "The date representation requires review.",
        "Check the original date without inventing missing precision.",
    )

for property_name in ("startDate", "endDate"):
    FIELD_RULES[SCHEMA + property_name] = (
        "DATE_DATATYPE_INVALID",
        "Incident date",
        "The date datatype does not match the semantic profile.",
        "Review the date format and available precision.",
    )

for property_uri in (
    FOAF + "name",
    THINX + "alias",
    HDS + "alias",
    THINX + "traffickerRaw",
    THINX + "interviewLocation",
    THINX + "interviewLocationRaw",
):
    FIELD_RULES[property_uri] = (
        "PROTECTION_INVALID",
        "Sensitive data protection",
        "A sensitive field does not meet the protection requirements.",
        "Contact the system administrator before uploading.",
    )

FIELD_RULES[THINX + "interviewPlace"] = (
    "INTERVIEW_PLACE_INVALID",
    "Interview location",
    "The protected interview location reference is invalid.",
    "Contact the system administrator.",
)

for property_name in (
    "locationLevel",
    "coercionExperienced",
    "coercionWitnessed",
):
    FIELD_RULES[THINX + property_name] = (
        "VOCABULARY_REVIEW",
        "Controlled vocabulary",
        "A value requires controlled vocabulary review.",
        "Check the approved vocabulary and source mapping.",
    )


def public_validation_report(report):
    """Expose only allowlisted feedback, never raw SHACL details."""

    counts = {
        "Violation": 0,
        "Warning": 0,
        "Info": 0,
    }

    issues = []

    for issue in report.get("issues", []):
        severity = issue.get("severity")

        if severity not in counts:
            severity = "Violation"

        counts[severity] += 1

        rule = FIELD_RULES.get(issue.get("property_uri"))

        # Recognise the known node-level date warning without
        # forwarding arbitrary SHACL message content.
        if (
            rule is None
            and issue.get("message") == (
                "Raw date has no structured representation. "
                "Review unparsed date in the run report."
            )
        ):
            rule = (
                "UNPARSED_DATE",
                "Date",
                "The source date could not be fully interpreted.",
                "Review the original date and its precision.",
            )

        if rule is None:
            rule = (
                "SEMANTIC_REVIEW",
                "Semantic record",
                "A record does not meet a semantic validation rule.",
                "Review the source mapping or contact the administrator.",
            )

        code, field, message, action = rule

        issues.append({
            "severity": severity,
            "code": code,
            "field": field,
            "message": message,
            "recommended_action": action,
        })

    can_upload = (
        report.get("can_upload") is True
        and not report.get("technical_error")
        and counts["Violation"] == 0
    )

    if report.get("technical_error") or (
        not can_upload and counts["Violation"] == 0
    ):
        counts["Violation"] += 1

        issues.append({
            "severity": "Violation",
            "code": "VALIDATION_INCOMPLETE",
            "field": "Semantic validation",
            "message": "Required validation could not be completed.",
            "recommended_action": (
                "Contact the administrator. Do not retry blindly."
            ),
        })

    if not can_upload:
        status = "blocked"
        summary = "Validation failed. Upload was blocked."
    elif counts["Warning"]:
        status = "passed_with_warnings"
        summary = "Validation passed, but some values require review."
    else:
        status = "passed"
        summary = "Semantic validation passed."

    return {
        "status": status,
        "can_upload": can_upload,
        "summary": summary,
        "counts": counts,
        "issues": issues[:100],
        "issues_truncated": len(issues) > 100,
    }
