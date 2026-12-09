"""Consent-owner consistency through the combined upload gate."""

import pytest

from rdflib import URIRef
from rdflib.namespace import RDF

from test_thinx_semantic_profile import (
    BASE,
    CONSENT,
    OWNER,
    VERSION,
    THINX,
    PROV,
    valid_graph,
    semantic_profile,
    assess,
)

from dt3_preupload_flow import DT3UploadBlocked


def test_matching_consent_owner_passes(
    valid_graph, semantic_profile, tmp_path
):
    _, profile = semantic_profile
    calls = []

    result = assess(
        valid_graph, profile, tmp_path, calls
    )

    assert result["validation_report"]["can_upload"]
    assert len(calls) == 1


@pytest.mark.parametrize(
    "scenario",
    [
        "missing",
        "different",
        "multiple",
        "missing_dataset_owner",
    ],
)
def test_invalid_consent_owner_blocks_upload(
    scenario,
    valid_graph,
    semantic_profile,
    tmp_path,
):
    _, profile = semantic_profile
    calls = []

    other = URIRef(BASE + "owner/other")

    valid_graph.add((other, RDF.type, PROV.Agent))

    if scenario == "missing":
        valid_graph.remove((
            CONSENT, THINX.dataOwner, OWNER
        ))

    elif scenario == "different":
        valid_graph.set((
            CONSENT, THINX.dataOwner, other
        ))

    elif scenario == "multiple":
        valid_graph.add((
            CONSENT, THINX.dataOwner, other
        ))

    elif scenario == "missing_dataset_owner":
        valid_graph.remove((
            VERSION, THINX.dataOwner, OWNER
        ))

    with pytest.raises(DT3UploadBlocked):
        assess(valid_graph, profile, tmp_path, calls)

    assert not calls
