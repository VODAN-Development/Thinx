"""Append validated N-Quads to an existing AllegroGraph repository."""

from collections import Counter
# Ali begin: Webview path import: regular expressions for the host clean-up
import re
# Ali end: Webview path import
from urllib.parse import quote, urlsplit

import requests

from rdflib import Dataset, URIRef

from sensitivity import Classification
from thinx_rdf_generator import resource_base


class AllegroGraphUploadError(RuntimeError):
    """Upload failed or could not be verified."""


class VersionAlreadyExists(AllegroGraphUploadError):
    """An existing dataset version must not be modified."""


# Ali begin: Readable failures: waiting times and plain-language causes of failed AllegroGraph requests
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 300

HTTP_REASONS = {
    400: "The server refused the request as malformed.",
    401: "The server refused the login. Check the username and password of this connection.",
    403: (
        "The login works, but this user may not use this repository. "
        "Ask the server's administrator for write access to it."
    ),
    404: "The repository was not found on the server. Check the repository name of this connection.",
    408: "The server gave up waiting for the request.",
    413: (
        "The data is larger than the server accepts in one upload. "
        "Ask the server's administrator to raise the limit."
    ),
    429: "The server limits the number of requests. Wait a few minutes and try again.",
    502: "A proxy in front of AllegroGraph could not reach it. The server may be restarting or down.",
    503: "AllegroGraph is unavailable at the moment, for example during maintenance.",
    504: "A proxy in front of AllegroGraph gave up waiting for it, probably because it was busy or slow.",
}


def request_failure_reason(exc):
    """Plain-language cause of a request that got no HTTP answer."""
    errors = requests.exceptions

    if isinstance(exc, errors.ConnectTimeout):
        return (
            f"No connection could be made within {CONNECT_TIMEOUT} seconds. The server may be down, "
            "or a firewall or the network may be blocking it."
        )

    if isinstance(exc, errors.ReadTimeout):
        return (
            f"The server accepted the connection but did not answer within {READ_TIMEOUT // 60} minutes. "
            "It may be overloaded or still busy with the request."
        )

    if isinstance(exc, errors.Timeout):
        return "The server did not answer in time."

    if isinstance(exc, errors.SSLError):
        return (
            "The secure (HTTPS) connection failed, for example because the server's "
            "certificate has expired or is not trusted."
        )

    if isinstance(exc, errors.ProxyError):
        return "A proxy between Thinx and AllegroGraph refused the connection."

    if isinstance(exc, errors.ConnectionError):
        return (
            "The connection could not be made or was broken off. The server name may be wrong, "
            "the server may be down or restarting, or the network dropped."
        )

    if isinstance(exc, errors.ChunkedEncodingError):
        return "The answer of the server broke off halfway."

    return "The request failed before the server answered."


def http_failure_reason(status):
    """Plain-language meaning of an HTTP status that is not a success."""
    if 300 <= status < 400:
        return (
            "The server sent the request on to another address. Check the host of this "
            "connection, for example https instead of http."
        )

    if status in HTTP_REASONS:
        return HTTP_REASONS[status]

    if status >= 500:
        return "The server had an internal problem."

    return "The server refused the request."
# Ali end: Readable failures


def repository_url(connection):
    host = connection["host"].strip()

    if "://" not in host:
        # Ali begin: HTTPS on port 443: a host without a scheme on port 443 is reached over https
        if str(connection["port"]).strip() == "443":
            host = "https://" + host
        else:
            host = "http://" + host
        # Ali end: HTTPS on port 443

    # Ali begin: Webview path: a host copied from the browser as https://host/webview is cut back to the server root
    host = re.sub(r"(?<!/)/webview(?:[/?#].*)?$", "", host, flags=re.IGNORECASE)
    # Ali end: Webview path

    parsed = urlsplit(host)

    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
    ):
        raise ValueError("Invalid AllegroGraph host.")

    hostname = parsed.hostname

    if hostname in ("localhost", "127.0.0.1"):
        hostname = "allegrograph"

    if (
        parsed.scheme != "https"
        and hostname != "allegrograph"
    ):
        raise ValueError("Remote AllegroGraph requires HTTPS.")

    port = int(connection["port"])

    if not 1 <= port <= 65535:
        raise ValueError("Invalid AllegroGraph port.")

    if parsed.port is not None and parsed.port != port:
        raise ValueError("Conflicting AllegroGraph ports.")

    repository = connection["repository"]

    if not isinstance(repository, str) or not repository.strip():
        raise ValueError("Repository name required.")

    if repository in (".", "..") or "/" in repository:
        raise ValueError("Invalid repository name.")

    if ":" in hostname:
        hostname = "[" + hostname + "]"

    return (
        f"{parsed.scheme}://{hostname}:{port}/repositories/"
        + quote(repository, safe="")
    )


def upload_nquads(payload, connection, *, version_uri):
    """Append exact validated bytes and verify both named graph sizes.

    Must only be called by the semantic validation gate.
    """

    resource_base(str(version_uri))

    if not isinstance(payload, bytes) or not payload:
        raise ValueError("Non-empty immutable N-Quads bytes required.")

    version = URIRef(version_uri)
    restricted = Classification.restricted_graph(version)

    dataset = Dataset()
    dataset.parse(data=payload, format="nquads")

    expected = Counter(
        context
        for _, _, _, context in dataset.quads(
            (None, None, None, None)
        )
    )

    if not expected or set(expected) - {version, restricted}:
        raise ValueError("Unexpected graph in upload payload.")

    if expected[version] <= 0:
        raise ValueError("Dataset version graph is empty.")

    url = repository_url(connection)

    auth = (
        connection["username"],
        connection["password"],
    )

    # Ali begin: Readable failures: each request names the server, the step and the cause in plain words
    where = f"{urlsplit(url).hostname}, repository {connection['repository']}"

    def request(method, path, step, **kwargs):
        try:
            response = requests.request(
                method,
                url + path,
                auth=auth,
                timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
                verify=True,
                allow_redirects=False,
                **kwargs,
            )
        except requests.RequestException as exc:
            raise AllegroGraphUploadError(
                f"No answer from AllegroGraph ({where}) while {step}. "
                f"{request_failure_reason(exc)} (Technical: {type(exc).__name__}.)"
            ) from None

        if not 200 <= response.status_code < 300:
            raise AllegroGraphUploadError(
                f"AllegroGraph ({where}) answered HTTP {response.status_code} while {step}. "
                + http_failure_reason(response.status_code)
            )

        return response

    def graph_size(context, step):
        response = request(
            "GET",
            "/size",
            step,
            params={"context": context.n3()},
            headers={"Accept": "text/plain"},
        )

        try:
            count = int(response.text.strip())

            if count < 0:
                raise ValueError()

            return count

        except ValueError:
            raise AllegroGraphUploadError(
                f"AllegroGraph ({where}) gave an unreadable answer while {step}: "
                "a number of statements was expected."
            ) from None

    def stored_now():
        """What a failed upload left behind, said in plain words."""
        try:
            stored = sum(
                graph_size(context, "checking what was stored")
                for context in (version, restricted)
            )
        except Exception:  ### this check only adds detail, so it never replaces the original error
            return (
                "Whether any of this version was stored could not be checked. Pushing again is safe: "
                "if the version has arrived by then, Thinx reports that it exists instead of storing it twice."
            )

        if stored == 0:
            return (
                "Nothing of this version is stored at this moment, so pushing again is safe. "
                "If the server still finishes the earlier upload first, Thinx reports that the "
                "version exists instead of storing it twice."
            )

        return (
            f"{stored} statements of this version are stored, so the server may have finished "
            "the upload after all. Check the repository before pushing again."
        )

    # Sequential version protection. Existing data is never deleted.
    for context in (version, restricted):
        if graph_size(context, "checking whether this version already exists") != 0:
            raise VersionAlreadyExists(
                "Dataset version already exists. "
                "Create a new version instead."
            )

    try:
        request(
            "POST",
            "/statements",
            "sending the data",
            headers={"Content-Type": "text/x-nquads"},
            params={"continueOnError": "false"},
            data=payload,
        )
    except AllegroGraphUploadError as exc:
        raise AllegroGraphUploadError(f"{exc} {stored_now()}") from None

    observed = {
        str(context): graph_size(context, "checking the stored data")
        for context in (version, restricted)
    }

    for context in (version, restricted):
        if observed[str(context)] != expected[context]:
            raise AllegroGraphUploadError(
                f"Upload to AllegroGraph ({where}) could not be verified: "
                f"{expected[context]} statements were sent to a graph of this version, "
                f"but {observed[str(context)]} are stored there. "
                "Inspect the repository before retrying."
            )
    # Ali end: Readable failures

    return {
        "success": True,
        "verified": True,
        "version_graph_triples": observed[str(version)],
        "restricted_graph_triples": observed[str(restricted)],
        "total_uploaded_quads": sum(observed.values()),
    }
