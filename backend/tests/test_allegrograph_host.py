# Tests for the AllegroGraph host clean-up: a browser /webview address points to the server root
import pytest

from thinx_allegrograph_transport import repository_url
from utils.allegrograph import AllegroGraphClient

ROOT = "https://agraph.example.test"
UPLOAD = "https://agraph.example.test:443/repositories/repo"

WEBVIEW_HOSTS = [
    "https://agraph.example.test/webview",
    "https://agraph.example.test/webview/",
    "https://agraph.example.test/WebView",
    "https://agraph.example.test/webview/#/repositories",
    "  https://agraph.example.test/webview  ",
]


def connection(host, port=443):
    return {"host": host, "port": port, "repository": "repo"}


@pytest.mark.parametrize("host", WEBVIEW_HOSTS)
def test_client_cuts_webview_path(host):
    client = AllegroGraphClient(host, 443, "repo", "user", "secret")
    assert client.host == ROOT


@pytest.mark.parametrize("host", WEBVIEW_HOSTS)
def test_upload_cuts_webview_path(host):
    assert repository_url(connection(host)) == UPLOAD


def test_host_without_scheme_and_webview():
    client = AllegroGraphClient("agraph.example.test/webview", 443, "repo", "user", "secret")
    assert client.host == ROOT
    assert repository_url(connection("agraph.example.test/webview")) == UPLOAD


def test_hostname_starting_with_webview_is_kept():
    host = "https://webview.example.test"
    assert AllegroGraphClient(host, 443, "repo", "user", "secret").host == host
    assert repository_url(connection(host)).startswith(host + ":443/")


def test_other_paths_still_rejected_by_upload():
    with pytest.raises(ValueError):
        repository_url(connection("https://agraph.example.test/other"))
