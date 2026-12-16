import io
import threading
import zipfile
from typing import Self

import pytest
from fastapi.testclient import TestClient

from vibesplain import main
from vibesplain.analysis import assistant, repository
from vibesplain.main import app


@pytest.mark.parametrize(
    "path",
    [
        "config/credentials.json", "secrets.yaml", "deploy/prod.tfvars", "keys/server.pem",
        "infra/terraform.tfstate", "id_rsa", "svc/service-account-prod.json", "a/b/tls.KEY",
    ],
)
def test_sensitive_filenames_are_detected(path: str) -> None:
    assert repository.is_sensitive_path(path)


@pytest.mark.parametrize("path", ["src/keyboard.py", "src/secretary.py", "docs/key-concepts.md", "app/credentials_form.tsx"])
def test_ordinary_filenames_are_not_flagged(path: str) -> None:
    assert not repository.is_sensitive_path(path)


def test_upload_skips_sensitive_files_and_counts_them() -> None:
    graph = repository.analyze_files(
        [("app.py", "x = 1\n"), ("config/credentials.json", '{"token": "abc"}'), ("deploy/prod.tfvars", 'k = "v"')],
        source_kind="upload",
        source_label="t",
    )

    assert [node["data"]["path"] for node in graph["nodes"]] == ["app.py"]
    assert graph["intake_exclusions"] == {"sensitive_filename": 2}


def _archive(revision: str, files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, data in files.items():
            bundle.writestr(f"demo-{revision}/{name}", data)
    return buffer.getvalue()


def test_github_intake_reports_every_kind_of_exclusion(monkeypatch: pytest.MonkeyPatch) -> None:
    revision = "b" * 40
    archive = _archive(
        revision,
        {
            "ok.py": b"x = 1\n",
            "big.py": b"#" * (repository.MAX_FILE_BYTES + 1),
            "latin.py": b"x = '\xe9'\n",
            "secrets.yaml": b"a: b\n",
            "node_modules/dep.js": b"var a = 1;\n",
            "photo.png": b"\x89PNG",
        },
    )

    def fake_download(url: str, *, accept: str, max_bytes: int) -> bytes:
        if url.endswith("/commits/main"):
            return f'{{"sha": "{revision}"}}'.encode()
        if "codeload" in url:
            return archive
        return b'{"default_branch": "main"}'

    monkeypatch.setattr(repository, "_download", fake_download)
    graph = repository.analyze_github_repository("https://github.com/acme/demo")

    assert graph["files_analyzed"] == 1
    assert graph["intake_exclusions"] == {
        "hidden_or_ignored_path": 1,
        "sensitive_filename": 1,
        "over_file_size_limit": 1,
        "not_utf8": 1,
    }
    assert graph["unsupported_files_excluded"] == 1


def test_github_file_count_limit_is_reported_not_silent(monkeypatch: pytest.MonkeyPatch) -> None:
    revision = "c" * 40
    monkeypatch.setattr(repository, "MAX_FILES", 2)
    archive = _archive(revision, {f"m{i}.py": b"x = 1\n" for i in range(5)})

    def fake_download(url: str, *, accept: str, max_bytes: int) -> bytes:
        if url.endswith("/commits/main"):
            return f'{{"sha": "{revision}"}}'.encode()
        return archive if "codeload" in url else b'{"default_branch": "main"}'

    monkeypatch.setattr(repository, "_download", fake_download)
    graph = repository.analyze_github_repository("https://github.com/acme/demo")

    assert graph["files_analyzed"] == 2
    assert graph["intake_exclusions"] == {"file_count_limit": 3}


def test_unexpected_github_json_is_a_validation_error_not_a_500() -> None:
    with pytest.raises(ValueError):
        repository._github_json(b"[1, 2]")


class _FakeResponse:
    status = 200

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def read(self, _limit: int) -> bytes:
        return b"{}"


def test_github_token_is_only_attached_as_an_unredirected_header(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[object] = []

    class FakeOpener:
        def open(self, request, timeout):  # type: ignore[no-untyped-def]
            seen.append(request)
            return _FakeResponse()

    monkeypatch.setattr(repository, "build_opener", lambda *_: FakeOpener())
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret")

    repository._download("https://api.github.com/repos/a/b", accept="x", max_bytes=10)
    repository._download("https://codeload.github.com/a/b/zip/abc", accept="x", max_bytes=10)

    api_request, archive_request = seen
    assert api_request.unredirected_hdrs["Authorization"] == "Bearer ghp_secret"  # type: ignore[attr-defined]
    assert "Authorization" not in api_request.headers  # type: ignore[attr-defined]  # not copied to redirects
    assert not archive_request.unredirected_hdrs  # type: ignore[attr-defined]


def test_analysis_time_budget_degrades_to_parser_gaps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(repository, "MAX_ANALYSIS_SECONDS", -1)
    graph = repository.analyze_files(
        [("a.py", "x = 1\n"), ("b.py", "y = 2\n")], source_kind="upload", source_label="t"
    )

    assert graph["analysis_time_limited"] is True
    assert graph["files_with_parser_gaps"] == 2
    assert all(node["data"]["parse_status"] == "recognized" for node in graph["nodes"])


def test_busy_service_returns_429(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "_analysis_slots", threading.BoundedSemaphore(1))
    body = {"label": "t", "files": [{"path": "a.py", "content": "x = 1\n"}]}
    client = TestClient(app)

    assert main._analysis_slots.acquire(blocking=False)  # simulate one analysis already running
    busy = client.post("/api/v1/analysis/files", json=body)
    main._analysis_slots.release()
    free = client.post("/api/v1/analysis/files", json=body)

    assert busy.status_code == 429
    assert free.status_code == 200
    # The slot is released even when analysis fails.
    bad = client.post("/api/v1/analysis/files", json={"label": "t", "files": [{"path": ".git/x.py", "content": "x"}]})
    assert bad.status_code == 422
    assert client.post("/api/v1/analysis/files", json=body).status_code == 200


def test_openai_model_is_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib

    monkeypatch.setenv("OPENAI_MODEL", "gpt-custom")
    reloaded = importlib.reload(assistant)
    try:
        assert reloaded.OPENAI_MODEL == "gpt-custom"
    finally:
        monkeypatch.delenv("OPENAI_MODEL")
        importlib.reload(assistant)
