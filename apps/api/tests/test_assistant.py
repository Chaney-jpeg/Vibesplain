from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from vibesplain.analysis import assistant
from vibesplain.main import app


def _node(node_id: str, title: str, path: str, snippet: str) -> dict[str, Any]:
    return {
        "id": node_id,
        "data": {
            "title": title,
            "path": path,
            "language": "Python",
            "snippet": snippet,
            "confidence": "Tree-sitter syntax evidence",
            "source_start_line": 1,
            "source_end_line": 3,
            "symbols": [{
                "kind": "function",
                "name": "validate_session",
                "start_line": 1,
                "end_line": 3,
                "excerpt": snippet,
            }],
        },
    }


def _graph_payload() -> dict[str, Any]:
    return {
        "question": "How does sign in use a session token?",
        "source_kind": "github",
        "source_label": "acme/service",
        "nodes": [
            _node("file:auth.py", "auth.py", "src/auth.py", "def validate_session(token): return token"),
            _node("file:orders.py", "orders.py", "src/orders.py", "def create_order(): return order"),
        ],
        "edges": [
            {
                "id": "edge:auth-orders",
                "source": "file:auth.py",
                "target": "file:orders.py",
                "label": "imports",
                "data": {"authority": "Parser-observed import candidate", "source_path": "src/orders.py", "start_line": 1},
            }
        ],
    }


def test_retrieval_matches_auth_terms_and_includes_adjacent_files() -> None:
    request = _graph_payload()
    nodes, edges = assistant.retrieve_evidence(request["question"], request["nodes"], request["edges"])

    assert {node["id"] for node in nodes} == {"file:auth.py", "file:orders.py"}
    assert len(edges) == 1
    assert edges[0]["authority"] == "Parser-observed import candidate"


def test_unmatched_question_does_not_call_openai(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected_call(*args: object) -> dict[str, object]:
        raise AssertionError("OpenAI must not be called without matched evidence")

    monkeypatch.setattr(assistant, "_call_openai", unexpected_call)
    graph = _graph_payload()

    result = assistant.answer_question(
        "What does the moon look like?",
        graph["source_kind"],
        graph["source_label"],
        graph["nodes"],
        graph["edges"],
        "sk-" + "x" * 40,
    )

    assert result["evidence_found"] is False
    assert result["citations"] == []


def test_answer_discards_model_citations_not_in_retrieved_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        assistant,
        "_call_openai",
        lambda *args: {
            "answer": "The auth file contains a session validator.",
            "citation_ids": ["file:auth.py", "made-up-file"],
            "focused_node_ids": ["file:orders.py", "unknown-file"],
        },
    )
    graph = _graph_payload()

    result = assistant.answer_question(
        graph["question"],
        graph["source_kind"],
        graph["source_label"],
        graph["nodes"],
        graph["edges"],
        "sk-" + "x" * 40,
    )

    assert result["evidence_found"] is True
    assert [citation["path"] for citation in result["citations"]] == ["src/auth.py"]
    assert set(result["focused_node_ids"]) == {"file:auth.py", "file:orders.py"}


def test_source_secrets_are_redacted_before_provider_request(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, str] = {}

    def fake_openai(api_key: str, system_prompt: str, user_prompt: str) -> dict[str, object]:
        captured["prompt"] = user_prompt
        return {
            "answer": "The auth file contains a session validator.",
            "citation_ids": ["file:auth.py"],
            "focused_node_ids": ["file:auth.py"],
        }

    monkeypatch.setattr(assistant, "_call_openai", fake_openai)
    graph = _graph_payload()
    graph["nodes"][0]["data"]["snippet"] = 'api_key = "sk-12345678901234567890"\npassword="private-value"'
    graph["nodes"][0]["data"]["symbols"][0]["excerpt"] = graph["nodes"][0]["data"]["snippet"]

    result = assistant.answer_question(
        graph["question"],
        graph["source_kind"],
        graph["source_label"],
        graph["nodes"],
        graph["edges"],
        "sk-" + "x" * 40,
    )

    assert "[REDACTED]" in captured["prompt"]
    assert "private-value" not in captured["prompt"]
    assert "sk-12345678901234567890" not in captured["prompt"]
    assert "[REDACTED]" in result["citations"][0]["snippet"]
    assert result["citations"][0]["line_start"] == 1


def test_api_requires_consent_and_session_key_is_not_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    api_key = "sk-" + "x" * 40
    headers = {"x-openai-api-key": api_key}

    denied = client.post(
        "/api/v1/assistant/session",
        headers=headers,
        json={"share_evidence_with_openai": False},
    )
    assert denied.status_code == 400

    created = client.post(
        "/api/v1/assistant/session",
        headers=headers,
        json={"share_evidence_with_openai": True},
    )
    assert created.status_code == 200
    assert "sk-" not in created.text
    assert created.headers["cache-control"] == "no-store"
    token = created.json()["session_token"]

    monkeypatch.setattr(
        assistant,
        "_call_openai",
        lambda *args: {
            "answer": "The session validator is in the auth file.",
            "citation_ids": ["file:auth.py"],
            "focused_node_ids": ["file:auth.py"],
        },
    )
    asked = client.post(
        "/api/v1/assistant/ask",
        headers={"x-vibesplain-session-token": token},
        json=_graph_payload(),
    )
    assert asked.status_code == 200
    assert asked.headers["cache-control"] == "no-store"
    assert asked.json()["citations"][0]["path"] == "src/auth.py"

    forgotten = client.delete(
        "/api/v1/assistant/session",
        headers={"x-vibesplain-session-token": token},
    )
    assert forgotten.status_code == 204
    expired = client.post(
        "/api/v1/assistant/ask",
        headers={"x-vibesplain-session-token": token},
        json=_graph_payload(),
    )
    assert expired.status_code == 401


def test_api_rejects_oversized_graph_context() -> None:
    request = _graph_payload()
    request["nodes"] = [_node(f"file:{index}", "auth.py", f"src/{index}.py", "x" * 2001) for index in range(2)]

    response = TestClient(app).post(
        "/api/v1/assistant/ask",
        headers={"x-vibesplain-session-token": "nonexistent-session-token-value"},
        json=request,
    )

    assert response.status_code == 422


def test_api_rejects_ambiguous_or_dangling_graph_ids() -> None:
    client = TestClient(app)
    duplicate_nodes = _graph_payload()
    duplicate_nodes["nodes"][1]["id"] = duplicate_nodes["nodes"][0]["id"]

    duplicate_response = client.post(
        "/api/v1/assistant/ask",
        headers={"x-vibesplain-session-token": "nonexistent-session-token-value"},
        json=duplicate_nodes,
    )
    assert duplicate_response.status_code == 422

    dangling_edge = _graph_payload()
    dangling_edge["edges"][0]["target"] = "missing-node"
    edge_response = client.post(
        "/api/v1/assistant/ask",
        headers={"x-vibesplain-session-token": "nonexistent-session-token-value"},
        json=dangling_edge,
    )
    assert edge_response.status_code == 422
