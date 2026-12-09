"""Fail-closed loading of versioned HDS CDM reference data."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from rdflib import Graph
from pyshacl import validate


DEFAULT_BUNDLE = (
    Path(__file__).resolve().parent / "ontology" / "hds"
)

SOURCE_REPOSITORY = (
    "https://github.com/VODAN-Development/"
    "HDS-Centralized-Common-Data-Model"
)

REQUIRED_FILES = (
    "hds-cdm.ttl",
    "hds-cdm-shapes.ttl",
    "LICENSE",
)


@dataclass(frozen=True)
class LoadedHDSCDM:
    source_commit: str
    source_version: str
    ontology: Graph
    shapes: Graph


def load_hds_cdm(bundle_dir=None):
    """Load and validate a locally pinned HDS CDM bundle.

    Raises RuntimeError if integrity, parsing or validation fails.
    No remote resources are fetched.
    """
    bundle = (
        Path(bundle_dir)
        if bundle_dir is not None
        else DEFAULT_BUNDLE
    )

    try:
        manifest = json.loads(
            (bundle / "manifest.json").read_text(
                encoding="utf-8"
            )
        )

        if manifest["source_repository"] != SOURCE_REPOSITORY:
            raise ValueError("Unexpected source repository")

        commit = manifest["source_commit"]
        version = manifest["source_version"]

        if not isinstance(commit, str) or not re.fullmatch(
            r"[0-9a-f]{40}", commit
        ):
            raise ValueError("Invalid source commit")

        if not isinstance(version, str) or not version.strip():
            raise ValueError("Invalid source version")

        if manifest["hash_algorithm"] != "SHA256":
            raise ValueError("Unsupported hash algorithm")

        hashes = manifest["files"]

        if set(hashes) != set(REQUIRED_FILES):
            raise ValueError("Unexpected bundle file manifest")

        snapshots = {}

        for filename in REQUIRED_FILES:
            expected = hashes[filename]

            if not isinstance(expected, str) or not re.fullmatch(
                r"[0-9a-fA-F]{64}", expected
            ):
                raise ValueError(
                    f"Invalid SHA256 entry: {filename}"
                )

            content = (bundle / filename).read_bytes()
            actual = hashlib.sha256(content).hexdigest()

            if actual != expected.lower():
                raise ValueError(
                    f"SHA256 mismatch: {filename}"
                )

            snapshots[filename] = content

        ontology = Graph().parse(
            data=snapshots["hds-cdm.ttl"],
            format="turtle",
        )

        shapes = Graph().parse(
            data=snapshots["hds-cdm-shapes.ttl"],
            format="turtle",
        )

        if not len(ontology) or not len(shapes):
            raise ValueError("Empty ontology or shapes graph")

        conforms, _, report = validate(
            ontology,
            shacl_graph=shapes,
            inference="none",
            meta_shacl=True,
            allow_warnings=False,
            allow_infos=False,
            do_owl_imports=False,
        )

        if not conforms:
            raise ValueError(
                f"HDS reference validation failed:\n{report}"
            )

        return LoadedHDSCDM(
            source_commit=commit,
            source_version=version,
            ontology=ontology,
            shapes=shapes,
        )

    except Exception as exc:
        raise RuntimeError(
            f"HDS CDM loading failed: {exc}"
        ) from exc