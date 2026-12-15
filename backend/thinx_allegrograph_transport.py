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

    def request(method, path, **kwargs):
        try:
            response = requests.request(
                method,
                url + path,
                auth=auth,
                timeout=(10, 120),
                verify=True,
                allow_redirects=False,
                **kwargs,
            )
        # Ali begin: Failure detail: the step and the kind of error are named, never the data or the address
        except requests.RequestException as exc:
            step = "upload" if path == "/statements" else "size check"
            raise AllegroGraphUploadError(
                f"AllegroGraph request failed during the {step} "
                f"({type(exc).__name__})."
            ) from None
        # Ali end: Failure detail

        if not 200 <= response.status_code < 300:
            raise AllegroGraphUploadError(
                f"AllegroGraph returned HTTP {response.status_code}."
            )

        return response

    def graph_size(context):
        response = request(
            "GET",
            "/size",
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
                "Invalid repository size response."
            ) from None

    # Sequential version protection. Existing data is never deleted.
    for context in (version, restricted):
        if graph_size(context) != 0:
            raise VersionAlreadyExists(
                "Dataset version already exists. "
                "Create a new version instead."
            )

    request(
        "POST",
        "/statements",
        headers={"Content-Type": "text/x-nquads"},
        params={"continueOnError": "false"},
        data=payload,
    )

    observed = {
        str(context): graph_size(context)
        for context in (version, restricted)
    }

    for context in (version, restricted):
        if observed[str(context)] != expected[context]:
            raise AllegroGraphUploadError(
                "Upload could not be verified. "
                "Inspect repository before retrying."
            )

    return {
        "success": True,
        "verified": True,
        "version_graph_triples": observed[str(version)],
        "restricted_graph_triples": observed[str(restricted)],
        "total_uploaded_quads": sum(observed.values()),
    }
