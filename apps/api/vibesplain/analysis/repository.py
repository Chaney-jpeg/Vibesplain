"""Repository snapshot intake and evidence-first graph construction."""

from __future__ import annotations

import hashlib
import io
import json
import posixpath
import re
import zipfile
from collections import Counter
from pathlib import PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from vibesplain.analysis.parser import (
    ParserUnavailableError,
    UnsupportedLanguageError,
    parse_source,
)
from vibesplain.languages.catalog import detect_language

MAX_FILES = 250
MAX_FILE_BYTES = 1_000_000
MAX_TOTAL_BYTES = 10_000_000
MAX_ARCHIVE_BYTES = 25_000_000
MAX_ARCHIVE_ENTRIES = 2_000
GITHUB_REDIRECT_HOSTS = {"api.github.com", "codeload.github.com", "github.com"}
IGNORED_PARTS = {
    ".git", ".hg", ".svn", "node_modules", "vendor", "dist", "build", "target",
    "__pycache__", ".venv", "venv", "coverage", ".next", ".nuxt", "out",
}
TONE_BY_CATEGORY = {
    "source": "green", "config": "yellow", "markup": "blue", "data": "purple", "docs": "cyan",
}


def _safe_path(path: str) -> str:
    value = path.replace("\\", "/")
    candidate = PurePosixPath(value)
    if not value or candidate.is_absolute() or ".." in candidate.parts or "\x00" in value:
        raise ValueError("Each file path must be a safe repository-relative path")
    if any(part in IGNORED_PARTS or part.startswith(".") for part in candidate.parts):
        raise ValueError("Hidden, generated, and vendor paths are excluded from analysis")
    return str(candidate)


def _candidate_module_names(expression: str) -> list[str]:
    names = re.findall(r"['\"]([^'\"]+)['\"]", expression)
    if names:
        return names
    match = re.search(r"(?:from|import|use|include)\s+([\w./:@-]+)", expression)
    return [match.group(1)] if match else []


def _line_for_import(expression: str, source: str, cursor: int) -> int:
    offset = source.find(expression, cursor)
    if offset < 0:
        offset = source.find(expression)
    return source.count("\n", 0, max(offset, 0)) + 1


def _resolve_local_import(importer: str, expression: str, paths: set[str]) -> str | None:
    candidates: list[str] = []
    parent = PurePosixPath(importer).parent
    for item in _candidate_module_names(expression):
        item = item.split(":")[0].split("#")[0]
        if not item or item.startswith(("http://", "https://", "@")):
            continue
        base = (parent / item) if item.startswith(".") else PurePosixPath(item)
        normalized = posixpath.normpath(str(base))
        if normalized.startswith(("../", "/")) or normalized in {".", ".."}:
            continue
        stem = normalized.rsplit(".", 1)[0] if PurePosixPath(normalized).suffix else normalized
        candidates.extend((normalized, stem))
        candidates.extend(stem + ext for ext in (".py", ".pyi", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".go", ".rs", ".java", ".kt", ".cs", ".rb", ".php", ".swift", ".scala"))
        candidates.extend(stem + "/index" + ext for ext in (".js", ".jsx", ".ts", ".tsx"))
        parts = stem.split("/")
        if len(parts) > 1:
            candidates.append("/".join(parts[-2:]))
    for candidate in candidates:
        if candidate in paths and candidate != importer:
            return candidate
        # Package imports can be resolved to a same-named repository module only
        # when exactly one path has that suffix; ambiguity stays unresolved.
        matches = [path for path in paths if path.endswith("/" + candidate)]
        if len(matches) == 1 and matches[0] != importer:
            return matches[0]
    return None


def analyze_files(
    files: list[tuple[str, str]],
    *,
    source_kind: str,
    source_label: str,
    revision: str | None = None,
    unsupported_files_excluded: int = 0,
) -> dict[str, object]:
    normalized: dict[str, str] = {}
    total_bytes = 0
    for raw_path, content in files:
        path = _safe_path(raw_path)
        if path in normalized:
            continue
        if detect_language(path) is None:
            unsupported_files_excluded += 1
            continue
        if len(normalized) >= MAX_FILES:
            raise ValueError(f"Analysis is limited to {MAX_FILES} files per snapshot")
        encoded_size = len(content.encode("utf-8"))
        if encoded_size > MAX_FILE_BYTES:
            continue
        total_bytes += encoded_size
        if total_bytes > MAX_TOTAL_BYTES:
            raise ValueError(f"Analysis is limited to {MAX_TOTAL_BYTES // 1_000_000} MB of source text")
        if detect_language(path) is not None:
            normalized[path] = content

    if not normalized:
        raise ValueError("No supported source, configuration, or documentation files were found")

    paths = set(normalized)
    nodes: list[dict[str, object]] = []
    edges: list[dict[str, object]] = []
    languages: Counter[str] = Counter()
    file_results: dict[str, dict[str, object]] = {}
    skipped = 0

    for path, content in sorted(normalized.items()):
        spec = detect_language(path)
        if spec is None:
            continue
        languages[spec.label] += 1
        try:
            result = parse_source(path, content).to_dict()
            parse_state = str(result["parse_status"])
            symbols = result["symbols"]
            imports = result["imports"]
        except (UnsupportedLanguageError, ParserUnavailableError, ValueError):
            parse_state, symbols, imports = "recognized", [], []
            skipped += 1
        lines = content.splitlines()
        snippet = "\n".join(lines[:12])[:700]
        node_id = "file:" + path
        nodes.append({
            "id": node_id,
            "type": "service",
            "position": {"x": 0, "y": 0},
            "data": {
                "title": PurePosixPath(path).name,
                "type": "Source file" if spec.category == "source" else f"{spec.category.title()} file",
                "language": spec.label,
                "path": path,
                "lines": str(max(1, len(lines))),
                "source_start_line": 1,
                "source_end_line": min(12, max(1, len(lines))),
                "snippet": snippet,
                "tone": TONE_BY_CATEGORY.get(spec.category, "green"),
                "confidence": "Tree-sitter syntax evidence" if parse_state in ("parsed", "partial") else "Language recognized; parser unavailable",
                "parse_status": parse_state,
                "symbols": symbols[:100],
                "limitations": result.get("limitations", []) if parse_state in ("parsed", "partial") else [],
            },
        })
        file_results[path] = {"id": node_id, "imports": imports, "content": content}

    file_ids = {path: str(value["id"]) for path, value in file_results.items()}
    for source_path, result in file_results.items():
        content = str(result["content"])
        cursor = 0
        for imp in result["imports"]:
            expression = str(imp.get("expression", ""))
            target_path = _resolve_local_import(source_path, expression, paths)
            if not target_path or target_path not in file_ids:
                continue
            line = int(imp.get("start_line") or _line_for_import(expression, content, cursor))
            cursor = content.find(expression, cursor) + len(expression)
            edge_id = f"import:{source_path}:{line}:{target_path}"
            edges.append({
                "id": edge_id,
                "source": file_ids[source_path],
                "target": file_ids[target_path],
                "label": "imports",
                "markerEnd": {"type": "arrowclosed"},
                "data": {
                    "authority": "Parser-observed import candidate",
                    "source_path": source_path,
                    "start_line": line,
                    "excerpt": expression[:300],
                },
            })

    # Arrange dependency roots left-to-right; unresolved cycles fall into the final layer.
    outgoing: dict[str, set[str]] = {node_id: set() for node_id in file_ids.values()}
    incoming: dict[str, set[str]] = {node_id: set() for node_id in file_ids.values()}
    for edge in edges:
        outgoing[str(edge["source"])].add(str(edge["target"]))
        incoming[str(edge["target"])].add(str(edge["source"]))
    roots = [node_id for node_id in file_ids.values() if not incoming[node_id]]
    levels: dict[str, int] = {node_id: 0 for node_id in roots}
    queue = list(roots)
    while queue:
        current = queue.pop(0)
        for target in outgoing[current]:
            if target not in levels:
                next_level = levels[current] + 1
                levels[target] = next_level
                queue.append(target)
    max_level = max(levels.values(), default=0)
    rows_by_level: Counter[int] = Counter()
    for node in nodes:
        level = min(levels.get(str(node["id"]), max_level + 1), 6)
        row = rows_by_level[level]
        rows_by_level[level] += 1
        node["position"] = {"x": level * 245 + 25, "y": row * 130 + 25}

    digest_material = "\n".join(f"{path}:{hashlib.sha256(content.encode()).hexdigest()}" for path, content in sorted(normalized.items()))
    return {
        "source": {"kind": source_kind, "label": source_label, "revision": revision},
        "snapshot_id": hashlib.sha256(digest_material.encode()).hexdigest()[:24],
        "nodes": nodes,
        "edges": edges,
        "files_analyzed": len(normalized),
        "files_with_parser_gaps": skipped,
        "unsupported_files_excluded": unsupported_files_excluded,
        "language_counts": dict(sorted(languages.items())),
        "coverage": "Static syntax and import evidence. Import edges are local candidates and may be unresolved or ambiguous.",
        "execution_observed": False,
    }


def parse_github_url(value: str) -> tuple[str, str, str | None]:
    parsed = urlparse(value.strip())
    if parsed.scheme != "https" or parsed.hostname != "github.com" or parsed.username or parsed.password:
        raise ValueError("Enter an https://github.com/owner/repository URL")
    pieces = [part for part in parsed.path.split("/") if part]
    if len(pieces) < 2 or pieces[0] in {"orgs", "users", "topics", "settings"}:
        raise ValueError("The GitHub URL must point to a repository")
    owner, repository = pieces[0], pieces[1].removesuffix(".git")
    ref = None
    if len(pieces) >= 4 and pieces[2] == "tree":
        ref = "/".join(pieces[3:])
    elif len(pieces) != 2:
        raise ValueError("Use a repository URL or a /tree/branch URL")
    return owner, repository, ref


class _GitHubRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        parsed = urlparse(newurl)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in GITHUB_REDIRECT_HOSTS
            or parsed.username
            or parsed.password
            or parsed.port not in {None, 443}
        ):
            raise ValueError("GitHub redirected to an untrusted host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(url: str, *, accept: str, max_bytes: int) -> bytes:
    parsed = urlparse(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in GITHUB_REDIRECT_HOSTS
        or parsed.username
        or parsed.password
        or parsed.port not in {None, 443}
    ):
        raise ValueError("Refusing to fetch a non-GitHub URL")
    request = Request(url, headers={"Accept": accept, "User-Agent": "Vibesplain/0.1"})
    opener = build_opener(_GitHubRedirect())
    try:
        with opener.open(request, timeout=12) as response:
            if response.status != 200:
                raise ValueError(f"Remote service returned HTTP {response.status}")
            payload = response.read(max_bytes + 1)
            if len(payload) > max_bytes:
                raise ValueError("The repository download exceeds the configured size limit")
            return payload
    except HTTPError as exc:
        if exc.code == 404:
            raise ValueError("Repository or branch not found; private repositories need GitHub sign-in support") from exc
        if exc.code == 403:
            raise ValueError("GitHub rate limit reached; try again later") from exc
        raise ValueError(f"GitHub returned HTTP {exc.code}") from exc
    except URLError as exc:
        raise ValueError("Could not reach GitHub from the API server") from exc


def _github_json(payload: bytes) -> dict[str, object]:
    try:
        value = json.loads(payload)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("GitHub returned an invalid JSON response") from exc
    if not isinstance(value, dict):
        raise TypeError("GitHub returned an unexpected response")
    return value


def analyze_github_repository(value: str) -> dict[str, object]:
    owner, repository, requested_ref = parse_github_url(value)
    safe_owner, safe_repo = quote(owner, safe="-_."), quote(repository, safe="-_.")
    api = f"https://api.github.com/repos/{safe_owner}/{safe_repo}"
    metadata = _github_json(_download(api, accept="application/vnd.github+json", max_bytes=1_000_000))
    ref = requested_ref or str(metadata.get("default_branch", "main"))
    quoted_ref = quote(ref, safe="-_.")
    commit_url = f"{api}/commits/{quoted_ref}"
    commit = _github_json(_download(commit_url, accept="application/vnd.github+json", max_bytes=1_000_000))
    revision = str(commit.get("sha", ""))
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("GitHub did not return a valid immutable commit SHA")
    archive_url = f"https://codeload.github.com/{safe_owner}/{safe_repo}/zip/{revision}"
    archive = _download(archive_url, accept="application/zip", max_bytes=MAX_ARCHIVE_BYTES)
    try:
        bundle = zipfile.ZipFile(io.BytesIO(archive))
    except zipfile.BadZipFile as exc:
        raise ValueError("GitHub returned an invalid repository archive") from exc
    files: list[tuple[str, str]] = []
    unsupported_files_excluded = 0
    entries = bundle.infolist()
    if len(entries) > MAX_ARCHIVE_ENTRIES:
        raise ValueError(f"Repository archive has more than {MAX_ARCHIVE_ENTRIES} entries")
    total = 0
    for entry in entries:
        if entry.is_dir() or entry.flag_bits & 0x1 or (entry.external_attr >> 16) & 0o170000 == 0o120000:
            continue
        parts = PurePosixPath(entry.filename).parts
        relative = "/".join(parts[1:])
        if not relative or len(files) >= MAX_FILES:
            continue
        try:
            path = _safe_path(relative)
        except ValueError:
            continue
        if detect_language(path) is None:
            unsupported_files_excluded += 1
            continue
        if entry.file_size > MAX_FILE_BYTES:
            continue
        total += entry.file_size
        if total > MAX_TOTAL_BYTES:
            break
        raw = bundle.read(entry)
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        files.append((path, content))
    return analyze_files(
        files,
        source_kind="github",
        source_label=f"{owner}/{repository}",
        revision=revision,
        unsupported_files_excluded=unsupported_files_excluded,
    )
