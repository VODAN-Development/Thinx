"""Tests for safe researcher-facing validation feedback."""

import json

from dt3_public_feedback import public_validation_report


THINX = "https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#"


def test_consent_violation_is_understandable():
    result = public_validation_report({
        "can_upload": False,
        "issues": [{
            "severity": "Violation",
            "property_uri": THINX + "underConsent",
        }],
    })

    assert result["status"] == "blocked"
    assert result["can_upload"] is False
    assert result["counts"]["Violation"] == 1

    issue = result["issues"][0]

    assert issue["code"] == "CONSENT_INVALID"
    assert issue["field"] == "Dataset consent"
    assert issue["recommended_action"]


def test_warning_does_not_block_upload():
    result = public_validation_report({
        "can_upload": True,
        "issues": [{
            "severity": "Warning",
            "property_uri": "https://w3id.org/dpv#hasPurpose",
        }],
    })

    assert result["status"] == "passed_with_warnings"
    assert result["can_upload"] is True
    assert result["counts"]["Warning"] == 1
    assert result["issues"][0]["code"] == "PURPOSE_REVIEW"


def test_no_issues_passes():
    result = public_validation_report({
        "can_upload": True,
        "issues": [],
    })

    assert result["status"] == "passed"
    assert result["can_upload"] is True
    assert not result["issues"]


def test_sensitive_details_are_not_exposed():
    result = public_validation_report({
        "can_upload": False,
        "summary": "PRIVATE_SUMMARY",
        "technical_error": "PRIVATE_EXCEPTION /secret/path",
        "issues": [{
            "severity": "Violation",
            "property_uri": THINX + "alias",
            "value": "PRIVATE_ACTOR_NAME",
            "record": "PRIVATE_RESOURCE_IDENTIFIER",
            "message": "PRIVATE_RAW_MESSAGE",
        }],
        "target_coverage": {
            "details": ["PRIVATE_COVERAGE_DETAILS"]
        },
    })

    serialized = json.dumps(result)

    assert "PRIVATE_" not in serialized
    assert "/secret/path" not in serialized

    assert result["issues"][0]["code"] == (
        "PROTECTION_INVALID"
    )


def test_unknown_property_is_not_exposed():
    result = public_validation_report({
        "can_upload": False,
        "issues": [{
            "severity": "Violation",
            "property_uri": "https://private.test/secret",
            "message": "Sensitive raw value",
        }],
    })

    assert "private.test" not in json.dumps(result)
    assert "Sensitive raw value" not in json.dumps(result)
    assert result["issues"][0]["code"] == "SEMANTIC_REVIEW"


def test_technical_failure_is_reported_safely():
    result = public_validation_report({
        "can_upload": False,
        "issues": [],
        "technical_error": "Internal database details",
    })

    assert result["can_upload"] is False
    assert result["counts"]["Violation"] == 1

    assert result["issues"][0]["code"] == (
        "VALIDATION_INCOMPLETE"
    )

    assert "Internal database details" not in json.dumps(result)


def test_large_report_retains_counts():
    result = public_validation_report({
        "can_upload": False,
        "issues": [
            {
                "severity": "Violation",
                "property_uri": THINX + "underConsent",
            }
            for _ in range(150)
        ],
    })

    assert result["counts"]["Violation"] == 150
    assert len(result["issues"]) == 100
    assert result["issues_truncated"] is True


def test_inconsistent_success_cannot_hide_violation():
    result = public_validation_report({
        "can_upload": True,
        "issues": [{
            "severity": "Violation",
            "property_uri": THINX + "underConsent",
        }],
    })

    assert result["can_upload"] is False
    assert result["status"] == "blocked"


def test_unparsed_date_warning_is_understandable():
    result = public_validation_report({
        "can_upload": True,
        "issues": [{
            "severity": "Warning",
            "message": (
                "Raw date has no structured representation. "
                "Review unparsed date in the run report."
            ),
        }],
    })

    assert result["can_upload"] is True
    assert result["issues"][0]["code"] == "UNPARSED_DATE"
