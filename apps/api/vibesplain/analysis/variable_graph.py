"""Link per-file variable evidence into a bounded, cross-file data-flow candidate graph.

Every edge is a static source-derived candidate. Resolution rules are deliberately
conservative: a binding resolves to the latest visible definition in the nearest scope,
call targets resolve only when exactly one same-group function has that name (same file
preferred), and imported names resolve only when the imported module defines a single
matching module-level binding. Ambiguous or unresolved links are omitted, never guessed.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from collections.abc import Mapping
from typing import Any

from vibesplain.analysis.variables import MODULE_SCOPE
from vibesplain.languages.catalog import detect_language

MAX_VARIABLE_NODES = 2_000
MAX_VARIABLE_EDGES = 4_000
MAX_RETURN_LINKS_PER_BINDING = 8

AUTHORITY_ASSIGNMENT = "Parser-observed assignment candidate"
AUTHORITY_SAME_FILE = "Resolver: same-file unique call target"
AUTHORITY_CROSS_FILE = "Resolver: cross-file unique name candidate"
AUTHORITY_IMPORT = "Resolver: import-name candidate"

_LIMITATIONS = [
    "Static candidate: attribute/property flows, aliasing, dynamic dispatch and runtime values are not modeled.",
]


def _group(language_id: str) -> str:
    return "python" if language_id == "python" else "js"


class _Index:
    def __init__(self, files: Mapping[str, Mapping[str, Any]]) -> None:
        self.parents: dict[tuple[str, int], int] = {}
        self.by_name: dict[tuple[str, int, str], list[dict[str, Any]]] = defaultdict(list)
        self.params: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
        self.functions: dict[tuple[str, str], list[tuple[str, int]]] = defaultdict(list)
        self.returns: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
        self.group: dict[str, str] = {}
        for path, result in files.items():
            evidence = result.get("variables") or {}
            self.group[path] = _group(str(result.get("language", "")))
            for scope in evidence.get("scopes", []):
                self.parents[(path, int(scope["key"]))] = int(scope["parent_key"])
                if scope["name"] != "<anonymous>":
                    self.functions[(self.group[path], str(scope["name"]))].append((path, int(scope["key"])))
            for definition in evidence.get("definitions", []):
                entry = {**definition, "path": path}
                self.by_name[(path, int(definition["scope_key"]), str(definition["name"]))].append(entry)
                if definition["param_index"] is not None:
                    self.params[(path, int(definition["scope_key"]))].append(entry)
            for item in evidence.get("returns", []):
                self.returns[(path, int(item["scope_key"]))].append(item)

    def resolve_binding(self, path: str, scope_key: int, name: str, position: int) -> dict[str, Any] | None:
        current = scope_key
        innermost = True
        seen = 0
        while seen < 64:
            candidates = self.by_name.get((path, current, name), [])
            visible = [item for item in candidates if int(item["order"]) <= position]
            if visible:
                return max(visible, key=lambda item: int(item["order"]))
            if candidates and not innermost:
                # Closures and module globals may be bound after the function text.
                return min(candidates, key=lambda item: int(item["order"]))
            if current == MODULE_SCOPE:
                return None
            current = self.parents.get((path, current), MODULE_SCOPE)
            innermost = False
            seen += 1
        return None

    def resolve_function(self, path: str, callee: str) -> tuple[str, int] | None:
        matches = self.functions.get((self.group.get(path, ""), callee), [])
        same_file = [item for item in matches if item[0] == path]
        matches = same_file or matches
        return matches[0] if len(matches) == 1 else None


def _node_id(entry: Mapping[str, Any]) -> str:
    return f"var:{entry['path']}:{entry['key']}:{entry['name']}"


def build_variable_graph(
    files: Mapping[str, Mapping[str, Any]],
    import_targets: Mapping[str, list[tuple[str, str]]],
) -> dict[str, object]:
    index = _Index(files)
    edges: dict[tuple[str, str, str, str], dict[str, object]] = {}
    used: dict[str, dict[str, Any]] = {}
    truncated = any(bool((result.get("variables") or {}).get("truncated")) for result in files.values())
    total_bindings = sum(len((result.get("variables") or {}).get("definitions", [])) for result in files.values())

    def add_edge(source: dict[str, Any], target: dict[str, Any], relation: str, label: str,
                 authority: str, path: str, line: int, excerpt: str) -> None:
        nonlocal truncated
        source_id, target_id = _node_id(source), _node_id(target)
        if source_id == target_id:
            return
        key = (source_id, target_id, relation, label)
        if key in edges:
            return
        new_nodes = len({source_id, target_id} - used.keys())
        if len(edges) >= MAX_VARIABLE_EDGES or len(used) + new_nodes > MAX_VARIABLE_NODES:
            truncated = True
            return
        used[source_id], used[target_id] = source, target
        edges[key] = {
            "id": f"{relation}:{source_id}>{target_id}:{line}:{len(edges)}",
            "source": source_id,
            "target": target_id,
            "label": label,
            "markerEnd": {"type": "arrowclosed"},
            "data": {
                "authority": authority,
                "relation": relation,
                "source_path": path,
                "start_line": line,
                "excerpt": excerpt[:300],
            },
        }

    for path, result in files.items():
        evidence = result.get("variables") or {}

        # 1. Assignment: names read on the right-hand side flow into the bound name.
        for definition in evidence.get("definitions", []):
            entry = {**definition, "path": path}
            position = int(definition["key"])
            for name in definition["reads"]:
                source = index.resolve_binding(path, int(definition["scope_key"]), name, position)
                relation, authority = "derives", AUTHORITY_ASSIGNMENT
                if source is None:
                    source = _resolve_imported(index, import_targets.get(path, []), name)
                    relation, authority = "imports", AUTHORITY_IMPORT
                if source is None:
                    continue
                label = "derives from" if relation == "derives" else "imported value"
                add_edge(source, entry, relation, label, authority, path,
                         int(definition["start_line"]), str(definition["excerpt"]))

            # 2. Return values: ``x = f()`` receives names that ``f`` returns.
            linked = 0
            for callee in definition["calls"]:
                target_function = index.resolve_function(path, callee)
                if target_function is None:
                    continue
                function_path, function_key = target_function
                authority = AUTHORITY_SAME_FILE if function_path == path else AUTHORITY_CROSS_FILE
                for returned in index.returns.get((function_path, function_key), []):
                    for name in returned["reads"]:
                        if linked >= MAX_RETURN_LINKS_PER_BINDING:
                            break
                        source = index.resolve_binding(
                            function_path, function_key, name, int(returned["start_byte"])
                        )
                        if source is not None:
                            linked += 1
                            add_edge(source, entry, "return", f"returned by {callee}()", authority, path,
                                     int(definition["start_line"]), str(definition["excerpt"]))

        # 3. Arguments: values read at a call site flow into the callee's parameters.
        for call in evidence.get("calls", []):
            target_function = index.resolve_function(path, str(call["callee"]))
            if target_function is None:
                continue
            function_path, function_key = target_function
            parameters = index.params.get((function_path, function_key), [])
            authority = AUTHORITY_SAME_FILE if function_path == path else AUTHORITY_CROSS_FILE
            for slot, names in call["args"]:
                parameter = next(
                    (
                        item for item in parameters
                        if (item["param_index"] == slot if isinstance(slot, int) else item["name"] == slot)
                    ),
                    None,
                )
                if parameter is None:
                    continue
                for name in names:
                    source = index.resolve_binding(path, int(call["scope_key"]), name, int(call["start_byte"]))
                    if source is None:
                        source = _resolve_imported(index, import_targets.get(path, []), name)
                    if source is not None:
                        add_edge(source, parameter, "argument", f"passes to {call['callee']}()", authority,
                                 path, int(call["start_line"]), str(call["excerpt"]))

    nodes = _build_nodes(used)
    edge_list = list(edges.values())
    _layout(nodes, edge_list)
    files_with_variables = sorted({str(entry["path"]) for entry in used.values()})
    cross_file = sum(
        1 for edge in edge_list
        if str(edge["source"]).split(":")[1] != str(edge["target"]).split(":")[1]
    )
    supported = sorted({
        spec.label for path, result in files.items()
        if (result.get("variables") or {}).get("definitions")
        if (spec := detect_language(path)) is not None
    })
    if supported:
        coverage = (
            f"Static variable flow candidates for {', '.join(supported)}: {total_bindings} bindings extracted, "
            f"{len(nodes)} linked by {len(edge_list)} relations across {len(files_with_variables)} files "
            f"({cross_file} cross-file). Links come from assignments, call arguments, return values and "
            "imported names resolved by unique-name rules; attribute flows, aliasing and dynamic dispatch "
            "are not modeled and nothing is a runtime trace."
        )
    else:
        coverage = (
            "No variable flow evidence was extracted. Variable analysis currently supports Python, "
            "JavaScript, TypeScript and TSX."
        )
    return {
        "variable_nodes": nodes,
        "variable_edges": edge_list,
        "variable_coverage": coverage,
        "variable_evidence_truncated": truncated,
        "variable_bindings_total": total_bindings,
    }


def _resolve_imported(index: _Index, imports: list[tuple[str, str]], name: str) -> dict[str, Any] | None:
    pattern = re.compile(r"(?<![\w$.])" + re.escape(name) + r"(?![\w$])")
    for expression, target_path in imports:
        if not pattern.search(expression):
            continue
        candidates = index.by_name.get((target_path, MODULE_SCOPE, name), [])
        if candidates:
            return max(candidates, key=lambda item: int(item["order"]))
    return None


def _build_nodes(used: Mapping[str, Mapping[str, Any]]) -> list[dict[str, object]]:
    nodes: list[dict[str, object]] = []
    for node_id, entry in sorted(used.items(), key=lambda item: (item[1]["path"], item[1]["start_line"], item[0])):
        path = str(entry["path"])
        spec = detect_language(path)
        is_parameter = entry["kind"] == "parameter"
        nodes.append({
            "id": node_id,
            "type": "service",
            "position": {"x": 0, "y": 0},
            "data": {
                "title": str(entry["name"]),
                "type": "Parameter" if is_parameter else "Variable",
                "language": spec.label if spec else "Unknown",
                "path": path,
                "graph_layer": "variable",
                "variable_scope": str(entry["scope_name"]),
                "variable_kind": str(entry["kind"]),
                "lines": str(max(1, int(entry["end_line"]) - int(entry["start_line"]) + 1)),
                "source_start_line": int(entry["start_line"]),
                "source_end_line": int(entry["end_line"]),
                "snippet": str(entry["excerpt"]),
                "tone": "blue" if is_parameter else "green",
                "confidence": "Tree-sitter syntax evidence · static candidate",
                "parse_status": "parsed",
                "limitations": list(_LIMITATIONS),
            },
        })
    return nodes


def _layout(nodes: list[dict[str, object]], edges: list[dict[str, object]]) -> None:
    ids = [str(node["id"]) for node in nodes]
    outgoing: dict[str, set[str]] = {node_id: set() for node_id in ids}
    incoming: dict[str, set[str]] = {node_id: set() for node_id in ids}
    for edge in edges:
        outgoing[str(edge["source"])].add(str(edge["target"]))
        incoming[str(edge["target"])].add(str(edge["source"]))
    levels: dict[str, int] = {node_id: 0 for node_id in ids if not incoming[node_id]}
    queue = deque(levels)
    while queue:
        current = queue.popleft()
        for target in outgoing[current]:
            if target not in levels:
                levels[target] = levels[current] + 1
                queue.append(target)
    fallback = max(levels.values(), default=0) + 1
    rows: Counter[int] = Counter()
    for node in nodes:
        level = min(levels.get(str(node["id"]), fallback), 8)
        node["position"] = {"x": level * 275 + 25, "y": rows[level] * 110 + 25}
        rows[level] += 1
