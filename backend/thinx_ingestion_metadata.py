"""Trusted metadata configuration for semantic ingestion."""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from rdflib import Graph, URIRef

import config

from thinx_rdf_generator import resource_base


# Ali begin: Manifest per connection: finds a connection's own manifest and spots demo addresses
def manifest_for_connection(default_path, connection_id):
    """Return connections/<id>/manifest.json beside the default manifest, if present."""
    default_path = Path(default_path)
    try:
        folder = str(UUID(connection_id))
    except ValueError:
        return default_path
    own = default_path.parent / "connections" / folder / "manifest.json"
    return own if own.is_file() else default_path


def connection_target(connection):
    """Return the part of a connection that a confirmation is bound to."""
    return {
        "host": str(connection.get("host", "")).strip().lower(),
        "port": str(connection.get("port", "")).strip(),
        "repository": str(connection.get("repository", "")).strip(),
    }


def allowlist_problem(connection):
    """Say why the server settings do not allow this target, or return None."""
    host = connection["host"]
    if "://" not in host:
        host = "http://" + host
    hostname = (urlsplit(host).hostname or "").lower()
    if hostname not in config.INGESTION_ALLOWED_HOSTS:
        return f"AllegroGraph host '{hostname}' is not in INGESTION_ALLOWED_HOSTS."

    repository = connection["repository"]
    if repository in config.INGESTION_ALLOWED_REPOSITORIES or any(
        repository.startswith(p) for p in config.INGESTION_REPO_PREFIXES
    ):
        return None
    return (
        f"Repository '{repository}' is not allowed for ingestion "
        "(see INGESTION_REPO_PREFIXES / INGESTION_ALLOWED_REPOSITORIES)."
    )


def is_fictional(uri):
    """Tell whether a URI uses a host name reserved for examples and tests."""
    host = (urlsplit(str(uri)).hostname or "").lower()
    return host.endswith((".test", ".example", ".invalid")) or host in (
        "example.com", "example.org", "example.net"
    )
# Ali end: Manifest per connection


def load_ingestion_manifest(
    manifest_path,
    connection_id,
    connection,
):
    # Ali begin: Manifest per connection: the connection's own manifest goes before the default one
    path = manifest_for_connection(manifest_path, connection_id)
    # Ali end: Manifest per connection

    manifest = json.loads(
        path.read_text(encoding="utf-8-sig")
    )

    # Ali begin: Draft check: goes first, because an empty draft has no kind of data yet
    if manifest.get("status") == "draft":
        raise ValueError("The dataset details are not confirmed yet. Confirm them at Step 5.")
    # Ali end: Draft check

    # Emre begin: configurable ingestion targets (real data opt-in via .env)
    if manifest.get("synthetic_only") is not True and not config.ALLOW_REAL_DATA_INGESTION:
        raise ValueError(
            "Real-data ingestion is disabled. Set ALLOW_REAL_DATA_INGESTION=true."
        )

    if manifest.get("connection_id") != connection_id:
        # Ali begin: Mismatch hint: says where the details of this connection are entered
        raise ValueError(
            "Connection does not match ingestion manifest. "
            "Confirm the dataset details of this connection at Step 5."
        )
        # Ali end: Mismatch hint

    # Ali begin: Target check: a confirmation for another server or repository is refused
    target = manifest.get("target")
    if target is not None and target != connection_target(connection):
        raise ValueError(
            "The connection now points to another server or repository. "
            "Confirm the dataset details again at Step 5."
        )
    # Ali end: Target check

    # Ali begin: Approval in the app: an administrator's approval of this exact target replaces the allowlist
    problem = allowlist_problem(connection)
    if problem and not (target and manifest.get("target_approval")):
        raise ValueError(problem)
    # Ali end: Approval in the app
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

    # Ali begin: Fictional metadata check: real data is never stored under demo consent or owner
    if manifest.get("synthetic_only") is not True:
        uris = [manifest["base_uri"], manifest["version_uri"]]
        uris += [term for triple in graph for term in triple if isinstance(term, URIRef)]
        if any(is_fictional(uri) for uri in uris):
            raise ValueError(
                "The real-data manifest or metadata.ttl still contains "
                "fictional example addresses."
            )
    # Ali end: Fictional metadata check

    return manifest, graph
