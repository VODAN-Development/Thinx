"""Each connection encrypts with its own data key; the key is handed over through the app."""

import json
import re

import pytest
from cryptography.fernet import Fernet

from data_protection import ENCRYPTED, UNREADABLE, protect_results
from test_connection_authorization import setup_accounts
from test_dt2_mapping_api import workflow, backend, post
from test_ingestion_manifests import FORM, confirm, made, put
from test_thinx_ingestion_api import ingestion, ingest

ADMIN = {"is_admin": True}


# Stored key, read past the app, which shows it only once
def key_of(w, connection_id):
    return w["module"].connection_manager.get_connection(connection_id)["data_keys"][0]


def show(w, connection_id):
    return post(w, f"/api/connections/{connection_id}/data-key", {})


def read(w, keys):
    tokens = re.findall(rb"enc:v1:[A-Za-z0-9_\-]+=*", w["upload_calls"][-1])
    rows = [{"v": t.decode()} for t in tokens]
    return {row["v"] for row in protect_results(rows, ADMIN, keys)}


def test_upload_is_readable_only_with_the_key_of_its_connection(made):
    other = post(made, "/api/connections", {**FORM, "name": "Other"}).get_json()["connection"]["id"]
    own_key, other_key = key_of(made, made["id"]), key_of(made, other)
    assert own_key != other_key

    assert confirm(made).status_code == 200
    assert ingest(made).status_code == 200
    assert "MockAlias" in read(made, [own_key])
    assert read(made, [other_key]) == {UNREADABLE}
    assert read(made, []) == {ENCRYPTED}


def test_key_is_shown_once(made):
    response = show(made, made["id"])
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.get_json()["data_key"] == key_of(made, made["id"])
    again = show(made, made["id"])
    assert again.status_code == 409 and "data_key" not in again.get_json()


def test_entered_key_is_not_shown(made):
    received = Fernet.generate_key().decode()
    put(made, f"/api/connections/{made['id']}", {**FORM, "data_key": received})
    assert show(made, made["id"]).status_code == 409


# The database answers with one encrypted value of the connection
@pytest.fixture
def stored(made, monkeypatch):
    from data_protection import encrypt_value, use_keys
    with use_keys([key_of(made, made["id"])]):
        token = encrypt_value("MockAlias")
    queries = []

    class Database:
        def __init__(self, *args):
            pass

        def execute_query(self, query):
            queries.append(query)
            return [{"value": f'"{token}"'}]

    monkeypatch.setattr(made["module"], "AllegroGraphClient", Database)
    made["queries"] = queries
    return made


@pytest.mark.parametrize("path, rows", [("/api/query", "results"), ("/api/encrypted-values", "values")])
def test_administrator_reads_only_with_the_entered_key(stored, path, rows):
    def ask(**more):
        return post(stored, path, {"query": "SELECT", "connection_id": stored["id"], **more})

    assert ask().get_json()[rows] == [{"value": ENCRYPTED}]
    assert ask(data_key=Fernet.generate_key().decode()).get_json()[rows] == [{"value": UNREADABLE}]
    assert ask(data_key=key_of(stored, stored["id"])).get_json()[rows] == [{"value": "MockAlias"}]
    asked = len(stored["queries"])
    assert ask(data_key="abc").status_code == 400
    assert len(stored["queries"]) == asked


def test_key_of_the_server_settings_does_not_read_for_an_administrator(made):
    from data_protection import encrypt_value
    assert protect_results([{"v": encrypt_value("MockAlias")}], ADMIN) == [{"v": ENCRYPTED}]


def test_received_key_is_used_and_the_earlier_one_still_reads(made):
    first = key_of(made, made["id"])
    received = Fernet.generate_key().decode()
    response = put(made, f"/api/connections/{made['id']}", {**FORM, "data_key": f" {received} "})
    assert response.status_code == 200
    assert key_of(made, made["id"]) == received
    stored = made["module"].connection_manager.get_connection(made["id"])["data_keys"]
    assert stored == [received, first]


def test_wrong_key_is_refused(made):
    assert put(made, f"/api/connections/{made['id']}", {**FORM, "data_key": "abc"}).status_code == 400


def test_keys_never_leave_with_the_connection_and_are_encrypted_on_disk(made):
    key = key_of(made, made["id"])
    listing = made["client"].get("/api/connections", headers=made["headers"]).get_data(as_text=True)
    assert key not in listing and "data_keys" not in listing
    assert key not in made["module"].connection_manager.storage_path.read_text()


def test_older_connection_gets_a_key_at_confirmation(made):
    manager = made["module"].connection_manager
    connections = manager._load_connections()
    for connection in connections:
        connection["data_keys"] = []
    manager._save_connections(connections)
    assert confirm(made).status_code == 200
    assert len(manager.get_connection(made["id"])["data_keys"]) == 1


def test_keys_are_archived_encrypted_on_delete(made):
    from secret_store import decrypt_secret
    key = key_of(made, made["id"])
    made["client"].delete(f"/api/connections/{made['id']}", headers=made["headers"])
    kept = next((made["folder"].parent / "_archive").glob("*/data_keys.enc")).read_text()
    assert key not in kept and decrypt_secret(kept) == key


def test_researcher_cannot_read_or_enter_a_key(backend):
    _, client, _, headers, _, _ = setup_accounts(backend)
    own = client.post("/api/connections", headers=headers, json=FORM).get_json()["connection"]["id"]
    assert client.post(f"/api/connections/{own}/data-key", headers=headers).status_code == 403
    assert client.put(f"/api/connections/{own}", headers=headers,
                      json={"data_key": Fernet.generate_key().decode()}).status_code == 403


def test_two_installations_with_the_same_key_make_the_same_identifiers(monkeypatch):
    from data_protection import stable_id, use_keys
    key, other, earlier = (Fernet.generate_key().decode() for _ in range(3))
    with use_keys([key]):
        first = stable_id("actor", "MockAlias")
    monkeypatch.setenv("ID_HMAC_KEY", "another-installation-with-its-own-secret-0123456789")
    with use_keys([key, earlier]):
        assert stable_id("actor", "MockAlias") == first
    with use_keys([other]):
        assert stable_id("actor", "MockAlias") != first
    assert stable_id("actor", "MockAlias") != first
