"""Trusted metadata configuration for semantic ingestion."""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from rdflib import Graph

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

    if manifest.get("synthetic_only") is not True:
        raise ValueError(
            "Only synthetic ingestion is currently enabled."
        )

    if manifest.get("connection_id") != connection_id:
        raise ValueError(
            "Connection does not match ingestion manifest."
        )

    host = connection["host"]

    if "://" not in host:
        host = "http://" + host

    hostname = urlsplit(host).hostname

    if hostname not in (
        "localhost", "127.0.0.1", "allegrograph"
    ):
        raise ValueError(
            "Synthetic ingestion requires local AllegroGraph."
        )

    # dsip_team begin: Team repository prefix: only repositories named thinx_team_* accept synthetic ingestion
    if not connection["repository"].startswith(
        "thinx_team_"
    ):
        raise ValueError(
            "Dedicated synthetic test repository required."
        )
    # dsip_team end: Team repository prefix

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
