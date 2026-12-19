"""Repository administrators share one app, each with their own connections and upload folder."""

import io

import pytest
from openpyxl import Workbook

from data_protection import UNREADABLE
from test_connection_data_keys import key_of, read
from test_dt2_mapping_api import COLUMNS, approved_payload, backend, post, workflow
from test_ingestion_manifests import FORM, confirm
from test_thinx_ingestion_api import ingest, ingestion

PASSWORD = "repository-admin-password"


# Workbook bytes with one mock record
def workbook(alias, columns=COLUMNS):
    book, buffer = Workbook(), io.BytesIO()
    book.active.append(columns)
    book.active.append(["2024", "MockTown", alias, "P001", 500])
    book.save(buffer)
    return buffer.getvalue()


# Logs a user in and gives them a test context of their own
def member(w, name, repository=None, **role):
    module = w["module"]
    user = module.user_manager.create_user(name, PASSWORD)
    response = w["client"].put(f"/api/admin/users/{user['id']}", json=role, headers=w["headers"])
    assert response.status_code == 200
    login = w["client"].post("/api/login", json={"username": name, "password": PASSWORD}).get_json()
    own = {**w, "user": user["id"], "headers": {"Authorization": "Bearer " + login["access_token"]}}
    if repository:
        made = post(own, "/api/connections", {**FORM, "name": name, "repository": repository})
        own["id"] = made.get_json()["connection"]["id"]
        own["folder"] = w["manifest_path"].parent / "connections" / own["id"]
    return own


def upload(w, content):
    return w["client"].post("/api/upload", headers=w["headers"],
                            data={"file": (io.BytesIO(content), "own.xlsx")})


@pytest.fixture
def team(ingestion):
    return (member(ingestion, "first", "thinx_team_first", is_repository_admin=True),
            member(ingestion, "second", "thinx_team_second", is_repository_admin=True))


def test_two_repository_admins_ingest_side_by_side(team, ingestion):
    ### Both upload before either goes on, as two people working at the same time would
    for w, alias in zip(team, ("AliasOne", "AliasTwo")):
        assert upload(w, workbook(alias)).status_code == 200
    for w, alias in zip(team, ("AliasOne", "AliasTwo")):
        response = post(w, "/api/apply-mapping", approved_payload(w))
        assert response.status_code == 200, response.get_json()
        w["ingestion_payload"] = {"connection_id": w["id"],
                                  "decision_record_id": response.get_json()["decision_record_id"]}
        assert confirm(w).status_code == 200
        response = ingest(w)
        assert response.status_code == 200, response.get_json()
        assert alias in read(w, [key_of(w, w["id"])])
    first, second = team
    assert read(second, [key_of(first, first["id"])]) == {UNREADABLE}
    ### The administrator's own upload is untouched
    assert ingestion["path"].is_file()


def test_repository_admin_sees_only_own_connections(team):
    first, second = team
    listed = first["client"].get("/api/connections", headers=first["headers"]).get_json()["connections"]
    assert [c["id"] for c in listed] == [first["id"]]
    assert post(first, f"/api/connections/{second['id']}/data-key", {}).status_code == 404
    assert post(first, "/api/encrypted-values", {"connection_id": second["id"]}).status_code == 404
    assert first["client"].get(f"/api/connections/{second['id']}/ingestion-details",
                               headers=first["headers"]).status_code == 404
    second["ingestion_payload"] = {"connection_id": first["id"], "decision_record_id": "x"}
    assert ingest(second).status_code == 404


def test_app_administration_stays_with_administrators(team):
    first, second = team
    client, headers = first["client"], first["headers"]
    assert client.get("/api/admin/users", headers=headers).status_code == 403
    assert client.put(f"/api/admin/users/{first['user']}", headers=headers,
                      json={"is_admin": True}).status_code == 403
    assert post(first, "/api/run-notebook", {}).status_code == 403


def test_administrator_cannot_take_or_replace_the_key_of_another_owner(team, ingestion):
    first, _ = team
    path = f"/api/connections/{first['id']}"
    assert post(ingestion, path + "/data-key", {}).status_code == 403
    assert ingestion["client"].put(path, headers=ingestion["headers"],
                                   json={"data_key": key_of(first, first["id"])}).status_code == 403
    assert post(first, path + "/data-key", {}).status_code == 200


def test_researcher_still_cannot_upload(ingestion):
    plain = member(ingestion, "plain", "thinx_team_plain")
    assert upload(plain, workbook("X")).status_code == 403
    assert not plain["module"].own_workspace(plain["user"]).exists()


def test_each_user_has_their_own_active_connection(team, ingestion):
    first, second = team

    def active(w):
        return w["client"].get("/api/connections/active", headers=w["headers"]).get_json()["connection"]

    assert active(first)["id"] == first["id"] and active(second)["id"] == second["id"]
    assert post(ingestion, f"/api/connections/{second['id']}/activate", {}).status_code == 200
    assert active(ingestion)["id"] == second["id"]
    assert active(first)["id"] == first["id"]
    assert "active_for" not in active(first)


def test_upload_folder_goes_with_a_deleted_user(team, ingestion):
    first, _ = team
    upload(first, workbook("X"))
    folder = first["module"].own_workspace(first["user"])
    assert (folder / "data.xlsx").is_file()
    assert ingestion["client"].delete(f"/api/admin/users/{first['user']}",
                                      headers=ingestion["headers"]).status_code == 200
    assert not folder.exists()
