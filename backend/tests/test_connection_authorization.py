from unittest.mock import Mock

from test_security import backend, _login_admin


def setup_accounts(backend):
    app_module, models, _ = backend
    client, admin_headers, admin_id = _login_admin(app_module)

    researcher = app_module.user_manager.create_user(
        "researcher",
        "researcher-test-password"
    )

    response = client.post(
        "/api/login",
        json={
            "username": "researcher",
            "password": "researcher-test-password"
        }
    )

    assert response.status_code == 200
    assert response.get_json()["user"]["is_admin"] is False

    researcher_headers = {
        "Authorization": "Bearer " + response.get_json()["access_token"]
    }

    connection = models.Connection(
        name="Admin repository",
        host="mock-host",
        repository="mock-admin-repo",
        username="mock-user",
        password="mock-password",
        user_id=admin_id
    )

    app_module.connection_manager.add_connection(connection)

    return (
        app_module,
        client,
        admin_headers,
        researcher_headers,
        connection,
        researcher
    )


def test_global_active_connection_is_not_shared(backend, monkeypatch):
    app_module, client, _, headers, _, _ = setup_accounts(backend)

    database = Mock()
    monkeypatch.setattr(app_module, "AllegroGraphClient", database)

    assert client.get(
        "/api/statistics", headers=headers
    ).status_code == 400

    assert client.get(
        "/api/data", headers=headers
    ).status_code == 400

    assert client.post(
        "/api/query",
        headers=headers,
        json={"query": "SELECT * WHERE { ?s ?p ?o }"}
    ).status_code == 400

    assert client.get(
        "/api/connections/active", headers=headers
    ).status_code == 404

    database.assert_not_called()


def test_explicit_foreign_connection_is_denied(backend, monkeypatch):
    app_module, client, _, headers, connection, _ = setup_accounts(backend)

    database = Mock()
    monkeypatch.setattr(app_module, "AllegroGraphClient", database)

    for endpoint in ("statistics", "data"):
        response = client.get(
            f"/api/{endpoint}?connection_id={connection.id}",
            headers=headers
        )
        assert response.status_code == 404

    response = client.post(
        "/api/query",
        headers=headers,
        json={
            "connection_id": connection.id,
            "query": "SELECT * WHERE { ?s ?p ?o }"
        }
    )

    assert response.status_code == 404
    database.assert_not_called()


def test_admin_active_connection_remains_available(backend, monkeypatch):
    app_module, client, headers, _, connection, _ = setup_accounts(backend)

    database = Mock()
    database.return_value.get_statistics.return_value = {
        "total_incidents": 6,
        "total_locations": 3,
        "total_victims": 0,
        "total_triples": 1240
    }

    monkeypatch.setattr(app_module, "AllegroGraphClient", database)

    response = client.get(
        "/api/connections/active",
        headers=headers
    )

    assert response.status_code == 200
    assert response.get_json()["connection"]["id"] == connection.id

    response = client.get(
        "/api/statistics",
        headers=headers
    )

    assert response.status_code == 200
    assert response.get_json()["statistics"]["total_incidents"] == 6

    database.assert_called_once()
