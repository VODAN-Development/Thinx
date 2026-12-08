"""D-T2: bind mapping approval to a dataset and researcher."""

import hashlib
import json
from io import BytesIO
from pathlib import Path

from itsdangerous import URLSafeTimedSerializer, BadSignature
from openpyxl import load_workbook


def sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def read_source_snapshot(base_dir):
    base_dir = Path(base_dir)

    candidates = []
    excel_path = base_dir / "data.xlsx"

    if excel_path.is_file():
        candidates.append(excel_path)

    uploads_dir = base_dir / "uploads"

    if uploads_dir.is_dir():
        candidates.extend(sorted(uploads_dir.glob("*.json")))

    if not candidates:
        raise FileNotFoundError("No uploaded dataset found.")

    if len(candidates) != 1:
        raise ValueError("Multiple datasets found. Select one dataset first.")

    path = candidates[0]
    raw = path.read_bytes()

    try:
        if path.suffix.lower() == ".xlsx":
            document = load_workbook(BytesIO(raw))
            sheet = document.worksheets[0]

            columns = list(next(sheet.iter_rows(
                min_row=1, max_row=1, values_only=True
            )))
        else:
            document = json.loads(raw)

            if (
                not isinstance(document, list)
                or not document
                or not all(isinstance(row, dict) for row in document)
            ):
                raise ValueError("Invalid JSON dataset.")

            columns = list(document[0])

            if any(set(row) != set(columns) for row in document):
                raise ValueError("JSON records have inconsistent columns.")

    except Exception as exc:
        raise ValueError("Dataset cannot be read safely.") from exc

    if not columns or any(
        not isinstance(c, str) or not c.strip() for c in columns
    ):
        raise ValueError("Invalid dataset headers.")

    if len(columns) != len(set(columns)):
        raise ValueError("Duplicate dataset headers.")

    return {
        "path": path,
        "sha256": sha256_bytes(raw),
        "columns": columns,
        "document": document,
    }


def approval_payload(plan, snapshot, researcher_id):
    canonical = json.dumps(
        plan,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")

    return {
        "researcher_id": str(researcher_id),
        "source_file": snapshot["path"].name,
        "source_sha256": snapshot["sha256"],
        "plan_sha256": sha256_bytes(canonical),
    }


def approval_signer(secret):
    return URLSafeTimedSerializer(
        secret, salt="thinx-dt2-plan-v1"
    )


def issue_approval_token(plan, snapshot, researcher_id, secret):
    return approval_signer(secret).dumps(
        approval_payload(plan, snapshot, researcher_id)
    )


def verify_approval_token(token, plan, snapshot, researcher_id, secret):
    if not isinstance(token, str) or not token:
        raise ValueError("Mapping approval token required.")

    try:
        received = approval_signer(secret).loads(token, max_age=1800)
    except BadSignature as exc:
        raise ValueError("Invalid or expired mapping approval.") from exc

    expected = approval_payload(plan, snapshot, researcher_id)

    if received != expected:
        raise ValueError(
            "Dataset, researcher or mandatory decisions changed. "
            "Review mappings again."
        )

    return expected
