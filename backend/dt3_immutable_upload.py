"""D-T3: Validate an RDF snapshot before passing its bytes to an uploader.

The uploader receives the same immutable bytes that were validated.
No database or network access is performed by this module.
"""

from pathlib import Path
from tempfile import TemporaryDirectory

from dt3_preupload_flow import (
    assess_rdf_before_upload,
    DT3UploadBlocked,
)
from dt3_validation_report import build_researcher_report
from dt3_required_target_guard import check_required_targets


def upload_validated_bytes(
    data_file,
    shapes_file,
    upload_bytes_function,
    *,
    required_class_iris=None,
):
    """Validate a frozen snapshot, then hand its bytes to the uploader."""

    if not callable(upload_bytes_function):
        raise TypeError("upload_bytes_function must be callable.")

    try:
        rdf_bytes = Path(data_file).read_bytes()
        shapes_bytes = Path(shapes_file).read_bytes()

        with TemporaryDirectory(prefix="dt3_snapshot_") as folder:
            snapshot_dir = Path(folder)
            rdf_snapshot = snapshot_dir / "data.ttl"
            shapes_snapshot = snapshot_dir / "shapes.ttl"

            rdf_snapshot.write_bytes(rdf_bytes)
            shapes_snapshot.write_bytes(shapes_bytes)

            report = assess_rdf_before_upload(
                str(rdf_snapshot),
                str(shapes_snapshot),
            )

            if (
                report["can_upload"] is True
                and required_class_iris is not None
            ):
                try:
                    coverage = check_required_targets(
                        str(rdf_snapshot),
                        str(shapes_snapshot),
                        required_class_iris,
                    )
                except Exception as exc:
                    report = build_researcher_report({
                        "conforms": False,
                        "issues": [],
                        "error": (
                            "Required target coverage failed: "
                            + str(exc)
                        ),
                    })
                else:
                    report["required_target_coverage"] = coverage

    except (OSError, ValueError) as exc:
        report = build_researcher_report({
            "conforms": False,
            "issues": [],
            "error": "Could not prepare RDF snapshot: " + str(exc),
        })
        raise DT3UploadBlocked(report) from exc

    if report["can_upload"] is not True:
        raise DT3UploadBlocked(report)

    # The callback receives immutable bytes, never the source file path.
    upload_result = upload_bytes_function(rdf_bytes)

    return {
        "upload_result": upload_result,
        "validation_report": report,
    }
