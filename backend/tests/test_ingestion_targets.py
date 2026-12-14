"""Ingestion target gate: synthetic by default, real data only when enabled (Emre)."""

import hashlib
import json

import pytest

import config
from thinx_ingestion_metadata import load_ingestion_manifest, manifest_for_connection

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


# Ali begin: Manifest per connection tests: own manifest first, default otherwise, demo metadata refused
OWN_ID = "11111111-2222-4333-8444-555555555555"


def _write_own(tmp_path, synthetic=True, **changes):
    folder = tmp_path / "connections" / OWN_ID
    folder.mkdir(parents=True)
    path = _write(folder, synthetic)
    manifest = json.loads(path.read_text())
    manifest.update({"connection_id": OWN_ID, "dataset_scope": "own-scope"}, **changes)
    path.write_text(json.dumps(manifest))
    return folder


def test_own_manifest_used_and_default_kept(tmp_path):
    default = _write(tmp_path)
    _write_own(tmp_path)
    own, _ = load_ingestion_manifest(default, OWN_ID, _conn())
    other, _ = load_ingestion_manifest(default, "c1", _conn())
    assert own["dataset_scope"] == "own-scope"
    assert other["dataset_scope"] == "scope-1"


def test_own_manifest_still_checks_connection(tmp_path):
    default = _write(tmp_path)
    _write_own(tmp_path, connection_id="c1")
    with pytest.raises(ValueError, match="Connection does not match"):
        load_ingestion_manifest(default, OWN_ID, _conn())


def test_connection_id_cannot_leave_the_folder(tmp_path):
    default = _write(tmp_path)
    assert manifest_for_connection(default, "../..") == default


def test_real_data_refuses_fictional_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ALLOW_REAL_DATA_INGESTION", True)
    default = _write(tmp_path)
    folder = _write_own(tmp_path, synthetic=False)
    (folder / "metadata.ttl").write_text(
        f"<{VERSION}> <https://w3id.org/dpv#hasPurpose> <https://example.test/purpose/demo> ."
    )
    with pytest.raises(ValueError, match="fictional example addresses"):
        load_ingestion_manifest(default, OWN_ID, _conn())


def test_real_data_refuses_fictional_base_uri(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ALLOW_REAL_DATA_INGESTION", True)
    default = _write(tmp_path)
    _write_own(tmp_path, synthetic=False, base_uri="https://example.test/resource/")
    with pytest.raises(ValueError, match="fictional example addresses"):
        load_ingestion_manifest(default, OWN_ID, _conn())
# Ali end: Manifest per connection tests
