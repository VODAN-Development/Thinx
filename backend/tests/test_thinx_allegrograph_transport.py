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
    ])

    with pytest.raises(AllegroGraphUploadError):
        upload_nquads(
            PAYLOAD, CONNECTION, version_uri=VERSION
        )

    assert len(calls) == 3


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
