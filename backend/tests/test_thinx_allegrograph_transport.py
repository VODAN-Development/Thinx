"""Tests for fail-closed AllegroGraph upload transport."""

from types import SimpleNamespace

import pytest
import requests

from thinx_allegrograph_transport import (
    upload_nquads,
    repository_url,
    AllegroGraphUploadError,
    VersionAlreadyExists,
)


VERSION = "https://example.test/dataset/version/1"
RESTRICTED = VERSION + "/restricted"

CONNECTION = {
    "host": "https://agraph.example.test",
    "port": 443,
    "repository": "synthetic",
    "username": "test-user",
    "password": "test-only",
}

PAYLOAD = (
    f'<https://example.test/s> <https://example.test/p> '
    f'"mock" <{VERSION}> .\n'
    f'<https://example.test/s> <https://example.test/q> '
    f'"encrypted-test-value" <{RESTRICTED}> .\n'
).encode("utf-8")


def fake_http(monkeypatch, responses):
    calls = []
    remaining = iter(responses)

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))

        status, content = next(remaining)

        return SimpleNamespace(
            status_code=status,
            text=content,
        )

    monkeypatch.setattr(requests, "request", request)

    return calls


def test_transport_uploads_exact_bytes(monkeypatch):
    calls = fake_http(monkeypatch, [
        (200, "0"),
        (200, "0"),
        (200, "2"),
        (200, "1"),
        (200, "1"),
    ])

    result = upload_nquads(
        PAYLOAD,
        CONNECTION,
        version_uri=VERSION,
    )

    assert result["verified"] is True
    assert result["total_uploaded_quads"] == 2

    assert [c[0] for c in calls] == [
        "GET", "GET", "POST", "GET", "GET"
    ]

    assert calls[2][2]["data"] == PAYLOAD

    assert calls[2][2]["headers"]["Content-Type"] == (
        "text/x-nquads"
    )

    assert calls[0][2]["params"]["context"] == (
        f"<{VERSION}>"
    )

    assert all(c[2]["verify"] is True for c in calls)

    assert all(
        c[2]["allow_redirects"] is False
        for c in calls
    )


@pytest.mark.parametrize("responses", [
    [(200, "20")],
    [(200, "0"), (200, "1")],
])
def test_existing_version_is_not_modified(
    monkeypatch, responses
):
    calls = fake_http(monkeypatch, responses)

    with pytest.raises(VersionAlreadyExists):
        upload_nquads(
            PAYLOAD, CONNECTION, version_uri=VERSION
        )

    assert all(c[0] == "GET" for c in calls)


def test_http_upload_error_is_not_success(monkeypatch):
    calls = fake_http(monkeypatch, [
        (200, "0"),
        (200, "0"),
        (500, "Synthetic server failure"),
        # Ali begin: Stored-state check: two read-only size requests follow the failed upload
        (200, "0"),
        (200, "0"),
    ])

    with pytest.raises(AllegroGraphUploadError, match="Nothing of this version is stored"):
        upload_nquads(
            PAYLOAD, CONNECTION, version_uri=VERSION
        )

    assert [c[0] for c in calls] == ["GET", "GET", "POST", "GET", "GET"]
    assert all(c[1].endswith("/size") for c in calls[3:])
        # Ali end: Stored-state check


def test_missing_repository_blocks_upload(monkeypatch):
    calls = fake_http(monkeypatch, [
        (404, "Repository does not exist"),
    ])

    with pytest.raises(AllegroGraphUploadError):
        upload_nquads(
            PAYLOAD, CONNECTION, version_uri=VERSION
        )

    assert len(calls) == 1
    assert calls[0][0] == "GET"


def test_graph_count_mismatch_is_not_success(monkeypatch):
    fake_http(monkeypatch, [
        (200, "0"),
        (200, "0"),
        (200, "2"),
        (200, "1"),
        (200, "0"),
    ])

    with pytest.raises(
        AllegroGraphUploadError,
        match="could not be verified",
    ):
        upload_nquads(
            PAYLOAD, CONNECTION, version_uri=VERSION
        )


def test_remote_http_is_rejected():
    connection = {
        **CONNECTION,
        "host": "http://remote.example.test",
    }

    with pytest.raises(ValueError, match="requires HTTPS"):
        repository_url(connection)


def test_local_docker_connection_supported():
    connection = {
        **CONNECTION,
        "host": "localhost",
        "port": 10035,
    }

    assert repository_url(connection) == (
        "http://allegrograph:10035/repositories/synthetic"
    )


def test_network_timeout_is_not_success(monkeypatch):
    def request(*args, **kwargs):
        raise requests.Timeout("Synthetic timeout")

    monkeypatch.setattr(requests, "request", request)

    with pytest.raises(AllegroGraphUploadError):
        upload_nquads(
            PAYLOAD, CONNECTION, version_uri=VERSION
        )


def test_redirect_is_rejected(monkeypatch):
    calls = fake_http(monkeypatch, [
        (302, ""),
    ])

    with pytest.raises(AllegroGraphUploadError):
        upload_nquads(
            PAYLOAD, CONNECTION, version_uri=VERSION
        )

    assert len(calls) == 1


def test_unexpected_named_graph_is_rejected(monkeypatch):
    calls = fake_http(monkeypatch, [])

    payload = PAYLOAD.replace(
        RESTRICTED.encode(),
        b"https://example.test/unexpected"
    )

    with pytest.raises(ValueError, match="Unexpected graph"):
        upload_nquads(
            payload, CONNECTION, version_uri=VERSION
        )

    assert not calls


# Ali begin: Readable failures: the message names the server, the step, the cause and what was stored
def test_upload_timeout_is_explained_and_reports_nothing_stored(monkeypatch):
    answers = iter([(200, "0"), (200, "0"), None, (200, "0"), (200, "0")])
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, kwargs["timeout"]))
        answer = next(answers)
        if answer is None:
            raise requests.exceptions.ReadTimeout("synthetic")
        return SimpleNamespace(status_code=answer[0], text=answer[1])

    monkeypatch.setattr(requests, "request", request)

    with pytest.raises(AllegroGraphUploadError) as caught:
        upload_nquads(PAYLOAD, CONNECTION, version_uri=VERSION)

    message = str(caught.value)
    assert "agraph.example.test, repository synthetic" in message
    assert "while sending the data" in message
    assert "did not answer within 5 minutes" in message
    assert "Nothing of this version is stored" in message
    assert "ReadTimeout" in message
    assert all(timeout == (10, 300) for _, timeout in calls)


def test_refused_permission_is_explained(monkeypatch):
    fake_http(monkeypatch, [(200, "0"), (200, "0"), (403, ""), (200, "0"), (200, "0")])

    with pytest.raises(AllegroGraphUploadError) as caught:
        upload_nquads(PAYLOAD, CONNECTION, version_uri=VERSION)

    message = str(caught.value)
    assert "answered HTTP 403 while sending the data" in message
    assert "write access" in message
    assert "pushing again is safe" in message


def test_wrong_login_is_explained_before_any_upload(monkeypatch):
    calls = fake_http(monkeypatch, [(401, "")])

    with pytest.raises(AllegroGraphUploadError, match="username and password"):
        upload_nquads(PAYLOAD, CONNECTION, version_uri=VERSION)

    assert [c[0] for c in calls] == ["GET"]
# Ali end: Readable failures
