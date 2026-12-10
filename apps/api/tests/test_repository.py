import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from vibesplain.analysis import repository
from vibesplain.main import app


def _parsed_import(path: str, content: str) -> dict[str, object]:
    imports = {
        "main.py": "import a",
        "a.py": "import b",
        "b.py": "import a",
    }
    expression = imports.get(path)
    return SimpleNamespace(
        to_dict=lambda: {
            "parse_status": "parsed",
            "symbols": [],
            "imports": [{"expression": expression, "start_line": 1}] if expression else [],
            "limitations": [],
        }
    )


def test_analyze_files_keeps_evidence_and_finishes_import_cycles(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(repository, "parse_source", _parsed_import)

    graph = repository.analyze_files(
        [
            ("main.py", "import a\n"),
            ("a.py", "import b\n"),
            ("b.py", "import a\n"),
            ("orphan_one.py", ""),
            ("orphan_two.py", ""),
            ("README.txt", "unsupported"),
        ],
        source_kind="upload",
        source_label="cycle-fixture",
    )

    assert graph["files_analyzed"] == 5
    assert graph["unsupported_files_excluded"] == 1
    assert len(graph["edges"]) == 3
    assert all(edge["data"]["authority"] == "Parser-observed import candidate" for edge in graph["edges"])
    assert all(node["data"]["source_start_line"] == 1 for node in graph["nodes"])
    assert all(node["position"]["x"] >= 0 and node["position"]["y"] >= 0 for node in graph["nodes"])
    positions = [tuple(node["position"].values()) for node in graph["nodes"]]
    assert len(positions) == len(set(positions))


def test_analyze_files_builds_evidence_backed_route_and_call_flows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parsed = {
        "routes.py": {
            "flow_symbols": [
                {"key": 0, "kind": "function", "name": "process_chat", "start_line": 2, "end_line": 3, "start_byte": 0, "end_byte": 45, "excerpt": "async def process_chat():\n    helper()"},
            ],
            "routes": [
                {"method": "POST", "path": "", "handler_name": "process_chat", "handler_start_byte": 0, "start_line": 1, "start_byte": 0, "excerpt": '@router.post("")', "convention": "Python route decorator convention"},
            ],
            "calls": [
                {"caller_key": 0, "caller_name": "process_chat", "target_name": "helper", "start_line": 3, "start_byte": 28, "excerpt": "helper()"},
            ],
        },
        "helpers.py": {
            "flow_symbols": [
                {"key": 0, "kind": "function", "name": "helper", "start_line": 1, "end_line": 2, "start_byte": 0, "end_byte": 22, "excerpt": "def helper():\n    pass"},
            ],
            "routes": [],
            "calls": [],
        },
    }

    def parse_with_flows(path: str, content: str) -> SimpleNamespace:
        return SimpleNamespace(
            to_dict=lambda: {
                "parse_status": "parsed",
                "symbols": [],
                "imports": (
                    [{"expression": "from helpers import helper", "start_line": 1}]
                    if path == "routes.py"
                    else []
                ),
                "flow_symbols": parsed[path]["flow_symbols"],
                "routes": parsed[path]["routes"],
                "calls": parsed[path]["calls"],
                "limitations": [],
            }
        )

    monkeypatch.setattr(repository, "parse_source", parse_with_flows)
    graph = repository.analyze_files(
        [
            ("routes.py", "from helpers import helper\nroute handler"),
            ("helpers.py", "helper declaration"),
        ],
        source_kind="upload",
        source_label="flow-fixture",
    )

    assert len(graph["flow_nodes"]) == 5
    assert len(graph["flow_edges"]) == 6
    authorities = {edge["data"]["authority"] for edge in graph["flow_edges"]}
    assert {
        "Python route decorator convention",
        "Resolver-derived same-language name candidate",
        "Parser-observed declaration location",
        "Parser-observed route location",
        "Parser-observed import candidate",
    } <= authorities
    source_files = [node for node in graph["flow_nodes"] if node["data"]["flow_kind"] == "source"]
    assert {node["data"]["path"] for node in source_files} == {"routes.py", "helpers.py"}
    source_files_by_path = {node["data"]["path"]: node for node in source_files}
    route_node = next(node for node in graph["flow_nodes"] if node["data"]["flow_kind"] == "route")
    assert any(
        edge["source"] == source_files_by_path["routes.py"]["id"]
        and edge["target"] == route_node["id"]
        and edge["label"] == "contains route"
        for edge in graph["flow_edges"]
    )
    assert any(
        edge["source"] == source_files_by_path["helpers.py"]["id"]
        and edge["label"] == "contains"
        for edge in graph["flow_edges"]
    )
    route_file_evidence = source_files_by_path["routes.py"]["data"]["flow_evidence"]
    assert {item["title"] for item in route_file_evidence} >= {
        "POST (router path unresolved)",
        "process_chat",
    }
    assert any(edge["label"] == "imports" for edge in graph["flow_edges"])
    flow_node_ids = {node["id"] for node in graph["flow_nodes"]}
    assert all(
        edge["source"] in flow_node_ids and edge["target"] in flow_node_ids
        for edge in graph["flow_edges"]
    )
    assert route_node["data"]["route_path"] == ""
    assert route_node["data"]["title"] == "POST (router path unresolved)"
    route_edge = next(edge for edge in graph["flow_edges"] if edge["data"]["authority"].startswith("Python"))
    assert route_edge["data"]["start_line"] == 1
    assert route_edge["data"]["excerpt"] == '@router.post("")'


def test_analyze_files_does_not_guess_ambiguous_call_targets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parsed = {
        "caller.py": [
            {"key": 0, "kind": "function", "name": "caller", "start_line": 1, "end_line": 2, "start_byte": 0, "end_byte": 20, "excerpt": "def caller(): helper()"},
        ],
        "one.py": [
            {"key": 0, "kind": "function", "name": "helper", "start_line": 1, "end_line": 1, "start_byte": 0, "end_byte": 12, "excerpt": "def helper(): pass"},
        ],
        "two.py": [
            {"key": 0, "kind": "function", "name": "helper", "start_line": 1, "end_line": 1, "start_byte": 0, "end_byte": 12, "excerpt": "def helper(): pass"},
        ],
    }

    def parse_with_ambiguous_call(path: str, content: str) -> SimpleNamespace:
        return SimpleNamespace(
            to_dict=lambda: {
                "parse_status": "parsed",
                "symbols": [],
                "imports": [],
                "flow_symbols": parsed[path],
                "calls": [
                    {"caller_key": 0, "caller_name": "caller", "target_name": "helper", "start_line": 2, "start_byte": 12, "excerpt": "helper()"},
                ] if path == "caller.py" else [],
                "routes": [],
                "limitations": [],
            }
        )

    monkeypatch.setattr(repository, "parse_source", parse_with_ambiguous_call)
    graph = repository.analyze_files(
        [("caller.py", "caller"), ("one.py", "helper"), ("two.py", "helper")],
        source_kind="upload",
        source_label="ambiguous-flow-fixture",
    )

    assert graph["flow_edges"] == []
    assert graph["flow_nodes"] == []


def test_extensionless_readme_is_supported_documentation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(repository, "parse_source", _parsed_import)

    graph = repository.analyze_files(
        [("README", "Project overview")],
        source_kind="upload",
        source_label="docs-only",
    )

    assert graph["files_analyzed"] == 1
    assert graph["nodes"][0]["data"]["language"] == "Markdown"


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/acme/project",
        "https://github.com.evil.example/acme/project",
        "https://github.com/acme/project/issues/3",
        "https://user:pass@github.com/acme/project",
    ],
)
def test_parse_github_url_rejects_non_repository_urls(url: str) -> None:
    with pytest.raises(ValueError):
        repository.parse_github_url(url)


def test_upload_analysis_endpoint_returns_repository_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(repository, "parse_source", _parsed_import)

    response = TestClient(app).post(
        "/api/v1/analysis/files",
        json={
            "label": "endpoint-fixture",
            "files": [
                {"path": "main.py", "content": "import a\n"},
                {"path": "a.py", "content": "import b\n"},
                {"path": "b.py", "content": "import a\n"},
            ],
        },
    )

    assert response.status_code == 200
    result = response.json()
    assert result["source"]["label"] == "endpoint-fixture"
    assert result["files_analyzed"] == 3
    assert len(result["nodes"]) == 3
    assert len(result["edges"]) == 3


def test_github_import_pins_and_analyzes_archive(monkeypatch: pytest.MonkeyPatch) -> None:
    revision = "a" * 40
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w") as archive:
        archive.writestr(f"demo-{revision}/main.py", "import a\n")
        archive.writestr(f"demo-{revision}/a.py", "import b\n")
        archive.writestr(f"demo-{revision}/README.txt", "documentation")

    def download(url: str, *, accept: str, max_bytes: int) -> bytes:
        if url.endswith("/repos/acme/demo"):
            return json.dumps({"default_branch": "main"}).encode()
        if url.endswith("/commits/main"):
            return json.dumps({"sha": revision}).encode()
        return archive_buffer.getvalue()

    monkeypatch.setattr(repository, "_download", download)
    monkeypatch.setattr(repository, "parse_source", _parsed_import)

    graph = repository.analyze_github_repository("https://github.com/acme/demo")

    assert graph["source"] == {"kind": "github", "label": "acme/demo", "revision": revision}
    assert graph["files_analyzed"] == 2
    assert graph["unsupported_files_excluded"] == 1
    assert len(graph["edges"]) == 1


def test_github_redirects_stay_on_allowlisted_hosts() -> None:
    redirect = repository._GitHubRedirect()

    with pytest.raises(ValueError, match="untrusted host"):
        redirect.redirect_request(
            repository.Request("https://api.github.com/repos/acme/project"),
            None,
            302,
            "Found",
            {},
            "https://127.0.0.1/private",
        )
