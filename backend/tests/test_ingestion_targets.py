"""Ingestion target gate: synthetic by default, real data only when enabled (Emre)."""

import hashlib
import json

import pytest

import config
from thinx_ingestion_metadata import load_ingestion_manifest

BASE = "https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/synthetic/resource/"
VERSION = BASE + "dataset/v1"


def _write(tmp_path, synthetic=True):
    manifest = {
        "synthetic_only": synthetic,
        "source_sha256": hashlib.sha256(b"x").hexdigest(),
        "connection_id": "c1",
        "dataset_scope": "scope-1",
        "version_uri": VERSION,
        "base_uri": BASE,
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    (tmp_path / "metadata.ttl").write_text("")
    return path


def _conn(host="localhost", repo="thinx_team_test"):
    return {"host": host, "repository": repo}


def test_synthetic_local_team_repo_allowed(tmp_path):
    manifest, _ = load_ingestion_manifest(_write(tmp_path), "c1", _conn())
    assert manifest["synthetic_only"] is True


def test_real_data_blocked_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ALLOW_REAL_DATA_INGESTION", False)
    with pytest.raises(ValueError, match="Real-data ingestion is disabled"):
        load_ingestion_manifest(_write(tmp_path, synthetic=False), "c1", _conn())


def test_real_data_allowed_to_listed_remote_repo(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ALLOW_REAL_DATA_INGESTION", True)
    monkeypatch.setattr(config, "INGESTION_ALLOWED_HOSTS", ("localhost", "agraph.eepa.be"))
    monkeypatch.setattr(config, "INGESTION_ALLOWED_REPOSITORIES", ("Kai", "Filmon"))
    manifest, _ = load_ingestion_manifest(
        _write(tmp_path, synthetic=False), "c1",
        _conn("https://AGRAPH.eepa.be:443", "Kai"),
    )
    assert manifest["synthetic_only"] is False


def test_unlisted_host_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ALLOW_REAL_DATA_INGESTION", True)
    with pytest.raises(ValueError, match="INGESTION_ALLOWED_HOSTS"):
        load_ingestion_manifest(
            _write(tmp_path, synthetic=False), "c1", _conn("evil.example.com", "Kai"))


def test_unlisted_repository_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "INGESTION_ALLOWED_HOSTS", ("agraph.eepa.be",))
    monkeypatch.setattr(config, "INGESTION_ALLOWED_REPOSITORIES", ("Kai",))
    with pytest.raises(ValueError, match="not allowed for ingestion"):
        load_ingestion_manifest(_write(tmp_path), "c1", _conn("agraph.eepa.be", "Kaix"))


def test_connection_mismatch_still_rejected(tmp_path):
    with pytest.raises(ValueError, match="Connection does not match"):
        load_ingestion_manifest(_write(tmp_path), "other", _conn())
