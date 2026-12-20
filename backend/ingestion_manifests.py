"""Ingestion manifests written by the app from what is entered in the web interface."""

import hashlib
import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS

from thinx_allegrograph_transport import repository_url
from thinx_ingestion_metadata import connection_target, is_fictional
from thinx_rdf_generator import resource_base
from thinx_semantic_profile import DCAT, DPV, PROV, THINX

TEXT_FIELDS = {
    "dataset_name": "Dataset name",
    "owner": "Data owner",
    "consent": "Consent reference",
    "purpose": "Purpose",
}
SYNTHETIC_TEXT = "Synthetic test data"
OPTIONAL_FIELDS = ("consent", "purpose")
MAX_TEXT = 200


# Folder of a connection's own manifest, beside the default manifest
def manifest_folder(default_path, connection_id):
    return Path(default_path).parent / "connections" / str(UUID(connection_id))


def read_manifest(default_path, connection_id):
    path = manifest_folder(default_path, connection_id) / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}


# The stored approval, valid only while the connection points to the approved target
def target_approval(manifest, connection):
    if manifest.get("target") != connection_target(connection):
        return None
    return manifest.get("target_approval")


# Checks the entered fields; a draft may be incomplete, a confirmation may not
def clean_details(data, complete=False):
    if not isinstance(data, dict):
        raise ValueError("Invalid dataset details.")

    synthetic = data.get("synthetic")
    if synthetic not in (True, False, None):
        raise ValueError("Choose whether the data is real or synthetic.")

    details = {
        "synthetic": synthetic,
        "value_review_required": data.get("value_review_required") is not False,
    }
    for field, label in TEXT_FIELDS.items():
        value = data.get(field) or ""
        if not isinstance(value, str) or len(value) > MAX_TEXT:
            raise ValueError(f"{label} must be a text of at most {MAX_TEXT} characters.")
        details[field] = " ".join(value.split())

    if complete:
        if synthetic is None:
            raise ValueError("Choose whether the data is real or synthetic.")
        for field, label in TEXT_FIELDS.items():
            if not details[field]:
                # Ali begin: Optional consent and purpose: real data may be stored without them
                if field in OPTIONAL_FIELDS and not synthetic:
                    continue
                # Ali end: Optional consent and purpose
                ### Only test data may go without an owner
                if not synthetic or field == "dataset_name":
                    raise ValueError(f"{label} is required.")
                details[field] = SYNTHETIC_TEXT
    return details


def _slug(text):
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:60]


def _digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


# An entered web address is kept; any other text gets an address under the dataset's base
def _resource(base, kind, text):
    if re.match(r"https?://", text, flags=re.IGNORECASE):
        resource_base(text)
        return URIRef(text), None
    name = "-".join(part for part in (_slug(text), _digest(text)) if part)
    return URIRef(f"{base}{kind}/{name}"), text


def _base_uri(connection):
    parts = urlsplit(repository_url(connection))
    default_port = {"https": 443, "http": 80}[parts.scheme]
    host = parts.netloc.removesuffix(f":{default_port}")
    return f"{parts.scheme}://{host}{parts.path}/resource/"


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(data)
    os.replace(temp, path)


def _write_manifest(default_path, connection_id, manifest):
    path = manifest_folder(default_path, connection_id) / "manifest.json"
    _write(path, json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8"))


# Creates or updates the manifest as a draft, which blocks uploads until it is confirmed
def save_draft(default_path, connection, details=None):
    manifest = read_manifest(default_path, connection["id"])
    if details is None:
        details = manifest.get("details") or clean_details({})
    ### An approval belongs to one server and repository and ends with them
    if manifest.get("target") != connection_target(connection):
        manifest.pop("target_approval", None)
    manifest.update({
        "status": "draft",
        "connection_id": connection["id"],
        "target": connection_target(connection),
        "details": details,
        "synthetic_only": details["synthetic"] is True,
        "value_review_required": details["value_review_required"],
    })
    for key in ("source_sha256", "confirmed_by", "confirmed_at"):
        manifest.pop(key, None)
    _write_manifest(default_path, connection["id"], manifest)


# Binds the details to one approved dataset and writes manifest.json and metadata.ttl
def confirm(default_path, connection, details, source_sha256, user_id, approve_target=False):
    details = clean_details(details, complete=True)
    manifest = read_manifest(default_path, connection["id"])

    scope = _slug(details["dataset_name"]) or _digest(details["dataset_name"])
    versions = manifest.get("versions") or {}
    last = versions.get(scope)
    if last is None:
        number = 1
    elif last["uploaded"] or last["source_sha256"] != source_sha256:
        number = last["number"] + 1
    else:
        number = last["number"]
    versions[scope] = {"number": number, "source_sha256": source_sha256, "uploaded": False}

    base = _base_uri(connection)
    version = URIRef(f"{base}dataset/{scope}/version/{number}")
    graph = Graph()
    resources = {}
    for field in ("owner", "consent", "purpose"):
        if not details[field]:
            continue
        resources[field], label = _resource(base, field, details[field])
        if label:
            graph.add((resources[field], RDFS.label, Literal(label)))

    if details["synthetic"] is False and any(map(is_fictional, (base, *resources.values()))):
        raise ValueError("Real data cannot use example addresses.")
    if len(set(resources.values())) != len(resources):
        raise ValueError("Owner, consent and purpose must be different.")

    graph.add((version, RDF.type, DCAT.Dataset))
    graph.add((version, RDF.type, THINX.DatasetVersion))
    graph.add((version, THINX.dataOwner, resources["owner"]))
    graph.add((resources["owner"], RDF.type, PROV.Agent))
    if "consent" in resources:
        graph.add((version, THINX.underConsent, resources["consent"]))
        graph.add((resources["consent"], RDF.type, DPV.Consent))
        graph.add((resources["consent"], THINX.dataOwner, resources["owner"]))
    if "purpose" in resources:
        graph.add((version, DPV.hasPurpose, resources["purpose"]))
        graph.add((resources["purpose"], RDF.type, DPV.Purpose))

    folder = manifest_folder(default_path, connection["id"])
    _write(folder / "metadata.ttl", graph.serialize(format="turtle").encode("utf-8"))

    now = datetime.now(timezone.utc).isoformat()
    approval = target_approval(manifest, connection)
    if approval is None and approve_target is True:
        approval = {"by": user_id, "at": now}

    manifest = {
        "status": "confirmed",
        "synthetic_only": details["synthetic"],
        "value_review_required": details["value_review_required"],
        "source_sha256": source_sha256,
        "connection_id": connection["id"],
        "target": connection_target(connection),
        "target_approval": approval,
        "dataset_scope": scope,
        "base_uri": base,
        "version_uri": str(version),
        "details": details,
        "versions": versions,
        "confirmed_by": user_id,
        "confirmed_at": now,
    }
    _write_manifest(default_path, connection["id"], manifest)
    return manifest


# Records that a version is in the repository, so the next confirmation gets a new number
def mark_uploaded(default_path, connection_id, version_uri):
    manifest = read_manifest(default_path, connection_id)
    entry = (manifest.get("versions") or {}).get(manifest.get("dataset_scope"))
    if entry and manifest.get("version_uri") == version_uri:
        entry["uploaded"] = True
        _write_manifest(default_path, connection_id, manifest)


# Keeps the encrypted data keys of a connection that is about to be deleted
def save_keys(default_path, connection_id, encrypted_keys):
    if encrypted_keys:
        path = manifest_folder(default_path, connection_id) / "data_keys.enc"
        _write(path, encrypted_keys.encode("ascii"))


# Moves the files of a deleted connection aside; they record under which consent data was stored
def archive(default_path, connection_id):
    folder = manifest_folder(default_path, connection_id)
    if not folder.is_dir():
        return None
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    target = folder.parent / "_archive" / f"{folder.name}_{stamp}"
    target.parent.mkdir(exist_ok=True)
    folder.rename(target)
    return target
