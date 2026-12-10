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
