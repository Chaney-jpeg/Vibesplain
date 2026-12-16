"""Repository snapshot intake and evidence-first graph construction."""

from __future__ import annotations

import hashlib
import io
import json
import os
import posixpath
import re
import zipfile
from collections import Counter
from pathlib import PurePosixPath
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from vibesplain.analysis.parser import (
    ParserUnavailableError,
    UnsupportedLanguageError,
    parse_source,
)
from vibesplain.analysis.variable_graph import build_variable_graph
from vibesplain.languages.catalog import detect_language

MAX_FILES = 250
MAX_FILE_BYTES = 1_000_000
MAX_TOTAL_BYTES = 10_000_000
MAX_ARCHIVE_BYTES = 25_000_000
MAX_ARCHIVE_ENTRIES = 2_000
MAX_ANALYSIS_SECONDS = 60
MAX_REPOSITORY_FLOW_SYMBOLS = 2_000
MAX_REPOSITORY_FLOW_ROUTES = 1_000
MAX_REPOSITORY_FLOW_EDGES = 4_000
MAX_REPOSITORY_FLOW_RELATION_EDGES = 1_750
MAX_SOURCE_FILE_FLOW_EXCERPTS = 12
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


_SENSITIVE_NAME = re.compile(
    r"(^|/)(credentials?(\.[\w-]+)*|secrets?(\.[\w-]+)*|service[-_]?account[\w.-]*\.json|id_(rsa|dsa|ecdsa|ed25519)(\.pub)?"
    r"|[\w.-]+\.(pem|key|p12|pfx|jks|keystore|tfvars|tfstate|kdbx))$",
    re.IGNORECASE,
)


def is_sensitive_path(path: str) -> bool:
    """Filenames that usually hold credentials; they are never read, shown, or sent to a model."""
    return bool(_SENSITIVE_NAME.search(path))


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
        python_relative = re.fullmatch(r"(\.+)([A-Za-z_][\w.]*)", item)
        if python_relative:
            # ``from .pkg.mod import x``: one dot is the importer's package, each extra dot goes up one level.
            package = parent
            for _ in range(len(python_relative.group(1)) - 1):
                package = package.parent
            base = package / python_relative.group(2).replace(".", "/")
        else:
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


def _resolve_flow_symbol(
    language: str,
    name: str,
    source_path: str,
    candidates: dict[tuple[str, str], list[dict[str, object]]],
) -> dict[str, object] | None:
    matches = candidates.get((language, name), [])
    same_file = [symbol for symbol in matches if symbol["path"] == source_path]
    matches = same_file or matches
    return matches[0] if len(matches) == 1 else None


def analyze_files(
    files: list[tuple[str, str]],
    *,
    source_kind: str,
    source_label: str,
    revision: str | None = None,
    unsupported_files_excluded: int = 0,
    intake_exclusions: dict[str, int] | None = None,
) -> dict[str, object]:
    exclusions: Counter[str] = Counter(intake_exclusions or {})
    normalized: dict[str, str] = {}
    total_bytes = 0
    for raw_path, content in files:
        path = _safe_path(raw_path)
        if path in normalized:
            continue
        if detect_language(path) is None:
            unsupported_files_excluded += 1
            continue
        if is_sensitive_path(path):
            exclusions["sensitive_filename"] += 1
            continue
        if len(normalized) >= MAX_FILES:
            raise ValueError(f"Analysis is limited to {MAX_FILES} files per snapshot")
        encoded_size = len(content.encode("utf-8"))
        if encoded_size > MAX_FILE_BYTES:
            exclusions["over_file_size_limit"] += 1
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
    deadline = monotonic() + MAX_ANALYSIS_SECONDS
    time_limited = False

    for path, content in sorted(normalized.items()):
        spec = detect_language(path)
        if spec is None:
            continue
        languages[spec.label] += 1
        try:
            if monotonic() > deadline:
                time_limited = True
                raise ParserUnavailableError("Analysis time budget exhausted")
            result = parse_source(path, content).to_dict()
            parse_state = str(result["parse_status"])
            symbols = result["symbols"]
            imports = result["imports"]
            flow_symbols = result.get("flow_symbols", [])
            calls = result.get("calls", [])
            routes = result.get("routes", [])
            flow_truncated = bool(result.get("flow_truncated", False))
            variables = result.get("variables", {})
        except (UnsupportedLanguageError, ParserUnavailableError, ValueError):
            parse_state, symbols, imports = "recognized", [], []
            flow_symbols, calls, routes, flow_truncated = [], [], [], False
            variables = {}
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
                "graph_layer": "file",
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
        file_results[path] = {
            "id": node_id,
            "imports": imports,
            "content": content,
            "language": spec.id,
            "flow_symbols": flow_symbols,
            "calls": calls,
            "routes": routes,
            "flow_truncated": flow_truncated,
            "variables": variables,
        }

    file_ids = {path: str(value["id"]) for path, value in file_results.items()}
    import_targets: dict[str, list[tuple[str, str]]] = {}
    for source_path, result in file_results.items():
        content = str(result["content"])
        cursor = 0
        for imp in result["imports"]:
            expression = str(imp.get("expression", ""))
            target_path = _resolve_local_import(source_path, expression, paths)
            if not target_path or target_path not in file_ids:
                continue
            import_targets.setdefault(source_path, []).append((expression, target_path))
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

    flow_nodes: list[dict[str, object]] = []
    flow_edges: list[dict[str, object]] = []
    flow_symbols_by_location: dict[tuple[str, int], dict[str, object]] = {}
    flow_candidates: dict[tuple[str, str], list[dict[str, object]]] = {}
    flow_truncated = False
    for path, result in file_results.items():
        language = str(result["language"])
        if result["flow_truncated"]:
            flow_truncated = True
        for symbol in result["flow_symbols"]:
            if len(flow_symbols_by_location) >= MAX_REPOSITORY_FLOW_SYMBOLS:
                flow_truncated = True
                break
            start_byte = int(symbol["start_byte"])
            symbol_id = f"symbol:{path}:{start_byte}"
            entry: dict[str, object] = {
                **symbol,
                "id": symbol_id,
                "path": path,
                "language": language,
            }
            flow_symbols_by_location[(path, start_byte)] = entry
            flow_candidates.setdefault((language, str(symbol["name"])), []).append(entry)
        if len(flow_symbols_by_location) >= MAX_REPOSITORY_FLOW_SYMBOLS:
            break

    flow_symbol_nodes: dict[str, dict[str, object]] = {}
    for entry in flow_symbols_by_location.values():
        path = str(entry["path"])
        spec = detect_language(path)
        if spec is None:
            continue
        symbol_id = str(entry["id"])
        node = {
            "id": symbol_id,
            "type": "service",
            "position": {"x": 0, "y": 0},
            "data": {
                "title": str(entry["name"]),
                "type": str(entry["kind"]).title(),
                "language": spec.label,
                "path": path,
                "lines": f'{entry["start_line"]}–{entry["end_line"]}',
                "source_start_line": int(entry["start_line"]),
                "source_end_line": int(entry["end_line"]),
                "snippet": str(entry["excerpt"]),
                "tone": TONE_BY_CATEGORY.get(spec.category, "green"),
                "confidence": "Parser-observed function or method declaration",
                "parse_status": "parsed",
                "graph_layer": "flow",
                "flow_kind": "symbol",
            },
        }
        flow_symbol_nodes[symbol_id] = node

    route_node_ids: set[str] = set()
    for path, result in file_results.items():
        language = str(result["language"])
        for route_index, route in enumerate(result["routes"]):
            if len(route_node_ids) >= MAX_REPOSITORY_FLOW_ROUTES:
                flow_truncated = True
                break
            method = str(route["method"])
            route_path = str(route["path"])
            start_line = int(route["start_line"])
            route_id = f"route:{path}:{start_line}:{route_index}"
            route_node_ids.add(route_id)
            spec = detect_language(path)
            if spec is None:
                continue
            route_title = f"{method} {route_path or '(router path unresolved)'}"
            route_node = {
                "id": route_id,
                "type": "service",
                "position": {"x": 0, "y": 0},
                "data": {
                    "title": route_title,
                    "type": "HTTP route",
                    "language": spec.label,
                    "path": path,
                    "lines": str(start_line),
                    "source_start_line": start_line,
                    "source_end_line": start_line,
                    "snippet": str(route["excerpt"]),
                    "tone": TONE_BY_CATEGORY.get(spec.category, "blue"),
                    "confidence": str(route["convention"]),
                    "parse_status": "statically recognized",
                    "graph_layer": "flow",
                    "flow_kind": "route",
                    "route_method": method,
                    "route_path": route_path,
                    "handler_name": str(route["handler_name"]),
                    "limitations": [
                        "The effective URL may include a router, group, or class prefix that is not resolved."
                    ],
                },
            }
            flow_nodes.append(route_node)
            handler = None
            handler_start = route.get("handler_start_byte")
            if handler_start is not None:
                handler = flow_symbols_by_location.get((path, int(handler_start)))
            if handler is None:
                handler = _resolve_flow_symbol(
                    language,
                    str(route["handler_name"]),
                    path,
                    flow_candidates,
                )
            if handler is None or len(flow_edges) >= MAX_REPOSITORY_FLOW_RELATION_EDGES:
                if len(flow_edges) >= MAX_REPOSITORY_FLOW_RELATION_EDGES:
                    flow_truncated = True
                continue
            flow_edges.append({
                "id": f"route-handler:{route_id}:{handler['id']}",
                "source": route_id,
                "target": str(handler["id"]),
                "label": "registers handler",
                "markerEnd": {"type": "arrowclosed"},
                "data": {
                    "authority": str(route["convention"]),
                    "resolution_status": "handler-declaration-matched",
                    "source_path": path,
                    "start_line": start_line,
                    "excerpt": str(route["excerpt"])[:300],
                },
            })

    for path, result in file_results.items():
        language = str(result["language"])
        for call in result["calls"]:
            if len(flow_edges) >= MAX_REPOSITORY_FLOW_RELATION_EDGES:
                flow_truncated = True
                break
            caller = flow_symbols_by_location.get((path, int(call["caller_key"])))
            target = _resolve_flow_symbol(
                language,
                str(call["target_name"]),
                path,
                flow_candidates,
            )
            if caller is None or target is None:
                continue
            flow_edges.append({
                "id": f'call:{path}:{call["start_byte"]}:{target["id"]}',
                "source": str(caller["id"]),
                "target": str(target["id"]),
                "label": f'calls {call["target_name"]}',
                "markerEnd": {"type": "arrowclosed"},
                "data": {
                    "authority": "Resolver-derived same-language name candidate",
                    "resolution_status": "unique-symbol-name-candidate",
                    "source_path": path,
                    "start_line": int(call["start_line"]),
                    "excerpt": str(call["excerpt"])[:300],
                },
            })

    used_symbol_ids = {
        str(edge[key])
        for edge in flow_edges
        for key in ("source", "target")
        if str(edge[key]) in flow_symbol_nodes
    }
    source_file_paths = {
        str(flow_symbol_nodes[symbol_id]["data"]["path"])
        for symbol_id in used_symbol_ids
    }
    source_file_paths.update(
        str(node["data"]["path"])
        for node in flow_nodes
        if node["data"]["flow_kind"] == "route"
    )
    file_nodes_by_path = {
        path: next(node for node in nodes if node["id"] == file_ids[path])
        for path in source_file_paths
        if path in file_ids
    }
    flow_source_nodes_by_path: dict[str, dict[str, object]] = {}
    for path, file_node in file_nodes_by_path.items():
        flow_source_nodes_by_path[path] = {
            **file_node,
            "id": f"source-file:{path}",
            "position": {"x": 0, "y": 0},
            "data": {**file_node["data"], "graph_layer": "file", "flow_kind": "source"},
        }

    source_evidence_by_path: dict[str, list[dict[str, object]]] = {
        path: [] for path in flow_source_nodes_by_path
    }
    for route_node in flow_nodes:
        if route_node["data"]["flow_kind"] != "route":
            continue
        route_data = route_node["data"]
        path = str(route_data["path"])
        if path not in source_evidence_by_path:
            continue
        source_evidence_by_path[path].append({
            "id": str(route_node["id"]),
            "kind": "route",
            "title": str(route_data["title"]),
            "start_line": int(route_data["source_start_line"]),
            "end_line": int(route_data["source_end_line"]),
            "authority": str(route_data["confidence"]),
            "excerpt": str(route_data["snippet"])[:300],
        })
    for symbol_id in sorted(used_symbol_ids):
        symbol_node = flow_symbol_nodes[symbol_id]
        symbol_data = symbol_node["data"]
        path = str(symbol_data["path"])
        if path not in source_evidence_by_path:
            continue
        source_evidence_by_path[path].append({
            "id": symbol_id,
            "kind": "symbol",
            "title": str(symbol_data["title"]),
            "start_line": int(symbol_data["source_start_line"]),
            "end_line": int(symbol_data["source_end_line"]),
            "authority": str(symbol_data["confidence"]),
            "excerpt": str(symbol_data["snippet"])[:300],
        })
    for path, excerpts in source_evidence_by_path.items():
        excerpts.sort(key=lambda excerpt: (int(excerpt["start_line"]), str(excerpt["title"])))
        source_node = flow_source_nodes_by_path[path]
        source_node["data"] = {
            **source_node["data"],
            "flow_evidence": excerpts[:MAX_SOURCE_FILE_FLOW_EXCERPTS],
        }

    for route_node in flow_nodes:
        route_data = route_node["data"]
        if route_data["flow_kind"] != "route":
            continue
        path = str(route_data["path"])
        source_node = flow_source_nodes_by_path.get(path)
        if source_node is None:
            continue
        if len(flow_edges) >= MAX_REPOSITORY_FLOW_EDGES:
            flow_truncated = True
            break
        flow_edges.append({
            "id": f"contains-route:{source_node['id']}:{route_node['id']}",
            "source": str(source_node["id"]),
            "target": str(route_node["id"]),
            "label": "contains route",
            "markerEnd": {"type": "arrowclosed"},
            "data": {
                "authority": "Parser-observed route location",
                "resolution_status": "source-location",
                "source_path": path,
                "start_line": int(route_data["source_start_line"]),
                "excerpt": str(route_data["snippet"])[:300],
            },
        })

    for symbol_id in sorted(used_symbol_ids):
        if len(flow_edges) >= MAX_REPOSITORY_FLOW_EDGES:
            flow_truncated = True
            break
        symbol_node = flow_symbol_nodes[symbol_id]
        path = str(symbol_node["data"]["path"])
        source_node = flow_source_nodes_by_path.get(path)
        if source_node is None:
            continue
        flow_edges.append({
            "id": f"contains-symbol:{source_node['id']}:{symbol_id}",
            "source": str(source_node["id"]),
            "target": symbol_id,
            "label": "contains",
            "markerEnd": {"type": "arrowclosed"},
            "data": {
                "authority": "Parser-observed declaration location",
                "resolution_status": "source-location",
                "source_path": path,
                "start_line": int(symbol_node["data"]["source_start_line"]),
                "excerpt": str(symbol_node["data"]["snippet"])[:300],
            },
        })

    file_path_by_id = {file_id: path for path, file_id in file_ids.items()}
    for edge in edges:
        source_path = file_path_by_id.get(str(edge["source"]))
        target_path = file_path_by_id.get(str(edge["target"]))
        source_node = flow_source_nodes_by_path.get(source_path or "")
        target_node = flow_source_nodes_by_path.get(target_path or "")
        if source_node is None or target_node is None:
            continue
        if len(flow_edges) >= MAX_REPOSITORY_FLOW_EDGES:
            flow_truncated = True
            break
        flow_edges.append({
            "id": f'flow-{edge["id"]}',
            "source": str(source_node["id"]),
            "target": str(target_node["id"]),
            "label": "imports",
            "markerEnd": {"type": "arrowclosed"},
            "data": edge["data"],
        })

    used_flow_node_ids = route_node_ids | {
        str(edge[key]) for edge in flow_edges for key in ("source", "target")
    }
    flow_nodes.extend(
        node for symbol_id, node in flow_symbol_nodes.items() if symbol_id in used_flow_node_ids
    )
    flow_nodes.extend(flow_source_nodes_by_path.values())
    flow_node_ids = {str(node["id"]) for node in flow_nodes}
    flow_edges = [
        edge
        for edge in flow_edges
        if str(edge["source"]) in flow_node_ids and str(edge["target"]) in flow_node_ids
    ]

    flow_outgoing: dict[str, set[str]] = {node_id: set() for node_id in flow_node_ids}
    flow_incoming: dict[str, set[str]] = {node_id: set() for node_id in flow_node_ids}
    for edge in flow_edges:
        flow_outgoing[str(edge["source"])].add(str(edge["target"]))
        flow_incoming[str(edge["target"])].add(str(edge["source"]))
    flow_levels = {node_id: 0 for node_id in flow_node_ids if not flow_incoming[node_id]}
    flow_queue = list(flow_levels)
    while flow_queue:
        current = flow_queue.pop(0)
        for target in flow_outgoing[current]:
            if target not in flow_levels:
                flow_levels[target] = flow_levels[current] + 1
                flow_queue.append(target)
    flow_rows: Counter[int] = Counter()
    for node in flow_nodes:
        node_id = str(node["id"])
        level = min(flow_levels.get(node_id, 0), 8)
        row = flow_rows[level]
        flow_rows[level] += 1
        node["position"] = {"x": level * 275 + 25, "y": row * 130 + 25}
    flow_languages = sorted(
        {
            spec.label
            for path, result in file_results.items()
            if result["calls"] or result["routes"]
            if (spec := detect_language(path)) is not None
        }
    )
    flow_summary = (
        f"Static flow syntax was extracted for {', '.join(flow_languages)}."
        if flow_languages
        else "No static flow syntax evidence was extracted from the analyzed files."
    )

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
        "flow_nodes": flow_nodes,
        "flow_edges": flow_edges,
        "flow_coverage": (
            f"{flow_summary} Static call edges are unique same-language name candidates. "
            "Ambiguous or unresolved targets are not linked; route prefixes and dynamic dispatch may be unknown."
        ),
        "flow_evidence_truncated": flow_truncated,
        **build_variable_graph(file_results, import_targets),
        "files_analyzed": len(normalized),
        "files_with_parser_gaps": skipped,
        "unsupported_files_excluded": unsupported_files_excluded,
        "intake_exclusions": dict(sorted(exclusions.items())),
        "analysis_time_limited": time_limited,
        "language_counts": dict(sorted(languages.items())),
        "coverage": (
            "Static syntax, import, route, and call evidence. Import edges are local candidates; "
            "route/call flows are source-derived approximations, never runtime traces."
        ),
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
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token and parsed.hostname == "api.github.com":
        # Unredirected: the credential is sent only to api.github.com, never to a redirect target.
        request.add_unredirected_header("Authorization", f"Bearer {token}")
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
        # ValueError so the API reports HTTP 422 instead of an unhandled 500.
        raise ValueError("GitHub returned an unexpected response")  # noqa: TRY004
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
    exclusions: Counter[str] = Counter()
    entries = bundle.infolist()
    if len(entries) > MAX_ARCHIVE_ENTRIES:
        raise ValueError(f"Repository archive has more than {MAX_ARCHIVE_ENTRIES} entries")
    total = 0
    for entry in entries:
        if entry.is_dir() or entry.flag_bits & 0x1 or (entry.external_attr >> 16) & 0o170000 == 0o120000:
            continue
        parts = PurePosixPath(entry.filename).parts
        relative = "/".join(parts[1:])
        if not relative:
            continue
        try:
            path = _safe_path(relative)
        except ValueError:
            exclusions["hidden_or_ignored_path"] += 1
            continue
        if detect_language(path) is None:
            unsupported_files_excluded += 1
            continue
        if is_sensitive_path(path):
            exclusions["sensitive_filename"] += 1
            continue
        if len(files) >= MAX_FILES:
            exclusions["file_count_limit"] += 1
            continue
        if entry.file_size > MAX_FILE_BYTES:
            exclusions["over_file_size_limit"] += 1
            continue
        if total + entry.file_size > MAX_TOTAL_BYTES:
            exclusions["total_size_limit"] += 1
            continue
        raw = bundle.read(entry)
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError:
            exclusions["not_utf8"] += 1
            continue
        total += entry.file_size
        files.append((path, content))
    return analyze_files(
        files,
        source_kind="github",
        source_label=f"{owner}/{repository}",
        revision=revision,
        unsupported_files_excluded=unsupported_files_excluded,
        intake_exclusions=dict(exclusions),
    )
