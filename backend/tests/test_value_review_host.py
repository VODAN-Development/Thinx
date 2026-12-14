"""The value review talks to a local Ollama, plus one address the deployment names."""

import json

import pytest

import dt2_value_review as review
from thinx_semantic_profile import load_semantic_profile

HOST = "http://192.0.2.10:11434"


def issue(number, text="5 May 2024"):
    return {"issue_id": f"{number}:d", "row": number, "field": review.DATE_FIELD,
            "kind": "unreadable_date", "original": text, "suggestion": None}


@pytest.fixture
def ollama(monkeypatch):
    calls = []

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"response": json.dumps({"suggestion": "2024-05-05"})}

    def answer(self, url, **kwargs):
        calls.append((url, kwargs["json"]["model"]))
        return Response()

    monkeypatch.setattr(review.requests.Session, "post", answer)
    monkeypatch.setenv("OLLAMA_HOST", HOST)
    monkeypatch.delenv("VALUE_REVIEW_OLLAMA_HOST", raising=False)
    return calls


def suggest(issues, **kwargs):
    return review.suggest_values(issues, load_semantic_profile()[0].ontology, **kwargs)


def test_other_hosts_are_refused_by_default(ollama):
    with pytest.raises(ValueError, match="Local Ollama endpoint"):
        suggest([issue(1)])
    assert not ollama


def test_only_the_named_host_is_added(ollama, monkeypatch):
    monkeypatch.setenv("VALUE_REVIEW_OLLAMA_HOST", "192.0.2.10")
    assert suggest([issue(1)], model="llama3.2:latest")[0]["suggestion"] == "2024-05-05"
    assert ollama == [(HOST + "/api/generate", "llama3.2:latest")]
    monkeypatch.setenv("OLLAMA_HOST", "http://192.0.2.11:11434")
    with pytest.raises(ValueError):
        suggest([issue(1)])


def test_cloud_models_are_refused(ollama, monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "http://ollama:11434")
    with pytest.raises(ValueError, match="Local Ollama model"):
        suggest([issue(1)], model="big-model:cloud")
    assert not ollama


def test_issues_beyond_the_limit_get_no_suggestion(ollama, monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "http://ollama:11434")
    result = suggest([issue(0, "unclear")] + [issue(n) for n in range(1, 26)])
    assert len(result) == 26 and len(ollama) == 20
    assert result[0]["suggestion"] is None and result[20]["suggestion"] and result[21]["suggestion"] is None
