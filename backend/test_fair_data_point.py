"""Deterministic FDP client regression tests."""

from unittest.mock import Mock

import pytest

from utils.fair_data_point import FairDataPointClient


DATASET = "https://fairdp.eepa.be/dataset/synthetic-test"

AGENT = {
    "@id": "_:publisher",
    "@type": ["http://xmlns.com/foaf/0.1/Agent"],
}

DATASET_NODE = {
    "@id": DATASET,
    "@type": ["http://www.w3.org/ns/dcat#Dataset"],
    "http://purl.org/dc/terms/title": [
        {"@value": "Synthetic dataset"}
    ],
}


def test_default_endpoint_and_tls():
    client = FairDataPointClient()

    assert client.fdp_url == "https://fairdp.eepa.be"
    assert client.verify_ssl is True


@pytest.mark.parametrize("reverse", [False, True])
def test_dataset_parser_is_order_independent(
    monkeypatch, reverse
):
    client = FairDataPointClient()

    nodes = [AGENT, DATASET_NODE]

    if reverse:
        nodes.reverse()

    response = Mock()
    response.json.return_value = nodes

    request = Mock(return_value=response)

    monkeypatch.setattr(client.session, "get", request)

    result = client.get_dataset_details(DATASET)

    assert result is not None
    assert result["id"] == DATASET
    assert result["title"] == "Synthetic dataset"

    assert request.call_args.kwargs["verify"] is True


@pytest.mark.parametrize("nodes", [
    [AGENT],
    [dict(DATASET_NODE, **{"@id": DATASET + "-other"})],
    [dict(DATASET_NODE, **{"@type": ["other"]})],
    [DATASET_NODE, DATASET_NODE],
])
def test_dataset_parser_rejects_invalid_matches(
    monkeypatch, nodes
):
    client = FairDataPointClient()

    response = Mock()
    response.json.return_value = nodes

    monkeypatch.setattr(
        client.session, "get",
        Mock(return_value=response)
    )

    assert client.get_dataset_details(DATASET) is None
