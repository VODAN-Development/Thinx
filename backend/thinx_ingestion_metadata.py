"""Trusted metadata configuration for semantic ingestion."""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from rdflib import Graph

import config

from thinx_rdf_generator import resource_base


def load_ingestion_manifest(
    manifest_path,
    connection_id,
    connection,
):
    path = Path(manifest_path)

    manifest = json.loads(
        path.read_text(encoding="utf-8-sig")
    )

    # Emre begin: configurable ingestion targets (real data opt-in via .env)
    if manifest.get("synthetic_only") is not True and not config.ALLOW_REAL_DATA_INGESTION:
        raise ValueError(
            "Real-data ingestion is disabled. Set ALLOW_REAL_DATA_INGESTION=true."
        )

    if manifest.get("connection_id") != connection_id:
        raise ValueError("Connection does not match ingestion manifest.")

    host = connection["host"]
    if "://" not in host:
        host = "http://" + host
    hostname = (urlsplit(host).hostname or "").lower()
    if hostname not in config.INGESTION_ALLOWED_HOSTS:
        raise ValueError(
            f"AllegroGraph host '{hostname}' is not in INGESTION_ALLOWED_HOSTS."
        )

    repository = connection["repository"]
    if not (
        repository in config.INGESTION_ALLOWED_REPOSITORIES
        or any(repository.startswith(p) for p in config.INGESTION_REPO_PREFIXES)
    ):
        raise ValueError(
            f"Repository '{repository}' is not allowed for ingestion "
            "(see INGESTION_REPO_PREFIXES / INGESTION_ALLOWED_REPOSITORIES)."
        )
    # Emre end

    fingerprint = manifest.get("source_sha256")

    if not isinstance(fingerprint, str) or not re.fullmatch(
        r"[0-9a-f]{64}", fingerprint
    ):
        raise ValueError("Invalid source fingerprint.")

    resource_base(manifest["base_uri"])
    resource_base(manifest["version_uri"])

    scope = manifest.get("dataset_scope")

    if not isinstance(scope, str) or not scope.strip():
        raise ValueError("Dataset scope required.")

    metadata_file = path.parent / "metadata.ttl"

    graph = Graph()

    graph.parse(
        data=metadata_file.read_bytes(),
        format="turtle",
    )

    return manifest, graph
