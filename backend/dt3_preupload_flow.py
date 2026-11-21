"""D-T3 combined pre-upload assessment.

Combines SHACL validation, explicit target coverage,
and researcher-readable reporting.

No network or AllegroGraph access is performed here.
An upload callback must be explicitly supplied.
"""

from dt3_shacl_validation import validate_rdf
from dt3_target_coverage import audit_target_coverage
from dt3_validation_report import build_researcher_report


class DT3UploadBlocked(RuntimeError):
    """Raised when pre-upload assessment does not pass."""

    def __init__(self, report):
        self.report = report
        super().__init__(
            report.get("summary", "D-T3 upload blocked.")
        )


def assess_rdf_before_upload(data_file, shapes_file):
    """Return one combined validation and coverage report."""

    validation = validate_rdf(data_file, shapes_file)

    # Parser and SHACL execution errors already fail closed.
    if validation.get("error"):
        return build_researcher_report(validation)

    try:
        coverage = audit_target_coverage(
            data_file, shapes_file
        )
    except Exception as exc:
        # A failed diagnostic must not silently become success.
        failed = {
            "conforms": False,
            "issues": validation.get("issues", []),
            "error": (
                "Target coverage audit failed: "
                + str(exc)
            ),
        }
        return build_researcher_report(failed)

    return build_researcher_report(
        validation,
        coverage_result=coverage,
    )


def upload_after_assessment(
    data_file, shapes_file, upload_function
):
    """Call the supplied uploader only if assessment passes."""

    report = assess_rdf_before_upload(
        data_file, shapes_file
    )

    if report["can_upload"] is not True:
        raise DT3UploadBlocked(report)

    result = upload_function(data_file)

    return {
        "upload_result": result,
        "validation_report": report,
    }
