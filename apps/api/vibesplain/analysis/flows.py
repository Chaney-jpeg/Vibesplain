"""Bounded syntax evidence for static function and route flows."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

CALL_NODE_TYPES: dict[str, frozenset[str]] = {
    "python": frozenset({"call"}),
    "javascript": frozenset({"call_expression"}),
    "typescript": frozenset({"call_expression"}),
    "tsx": frozenset({"call_expression"}),
    "java": frozenset({"method_invocation"}),
    "go": frozenset({"call_expression"}),
    "rust": frozenset({"call_expression"}),
    "csharp": frozenset({"invocation_expression"}),
    "php": frozenset({"function_call_expression", "member_call_expression", "scoped_call_expression"}),
    "swift": frozenset({"call_expression"}),
    "kotlin": frozenset({"call_expression"}),
}

ROUTE_PATTERNS: dict[str, tuple[str, ...]] = {
    "python": ("FastAPI/Flask-style route decorators",),
    "javascript": ("Express-style app/router methods",),
    "typescript": ("Express-style app/router methods",),
    "tsx": ("Express-style app/router methods",),
    "java": ("Spring mapping annotations",),
    "kotlin": ("Spring mapping annotations",),
    "go": ("Gin-style router methods", "net/http HandleFunc"),
}

FUNCTION_NODE_TYPES = frozenset(
    {
        "function_definition",
        "function_declaration",
        "function_item",
        "method_definition",
        "method_declaration",
        "method",
        "singleton_method",
    }
)

HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options"})
ROUTE_ANNOTATION_METHODS = {
    "GetMapping": "GET",
    "PostMapping": "POST",
    "PutMapping": "PUT",
    "PatchMapping": "PATCH",
    "DeleteMapping": "DELETE",
    "RequestMapping": "HTTP",
}


@dataclass(frozen=True, slots=True)
class FlowSymbolEvidence:
    key: int
    kind: str
    name: str
    start_line: int
    end_line: int
    start_byte: int
    end_byte: int
    excerpt: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class CallEvidence:
    caller_key: int
    caller_name: str
    target_name: str
    start_line: int
    start_byte: int
    excerpt: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RouteEvidence:
    method: str
    path: str
    handler_name: str
    handler_start_byte: int | None
    start_line: int
    start_byte: int
    excerpt: str
    convention: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _raw(node, source: bytes) -> str:
    return source[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def _name_node(node):
    child = node.child_by_field_name("name")
    if child is not None:
        return child
    for candidate in node.named_children[:5]:
        if candidate.type in {"identifier", "type_identifier", "simple_identifier", "name", "constant"}:
            return candidate
    return None


def _function_kind(node_type: str) -> str | None:
    if node_type not in FUNCTION_NODE_TYPES:
        return None
    return "method" if "method" in node_type or node_type == "singleton_method" else "function"


def _call_target(node, source: bytes) -> str:
    target = None
    for field in ("function", "name", "method", "target"):
        target = node.child_by_field_name(field)
        if target is not None:
            break
    if target is None:
        target = next(iter(node.named_children), None)
    if target is None:
        return ""
    expression = _raw(target, source).strip()
    match = re.search(r"([A-Za-z_$][\w$]*)\s*$", expression)
    return match.group(1) if match else ""


def _arguments_node(node):
    for field in ("arguments", "argument_list", "args"):
        arguments = node.child_by_field_name(field)
        if arguments is not None:
            return arguments
    return next(
        (child for child in node.named_children if child.type in {"arguments", "argument_list"}),
        None,
    )


def _string_value(node, source: bytes) -> str | None:
    value = _raw(node, source).strip()
    if len(value) >= 2 and value[0] in {"'", '"', "`"} and value[-1] == value[0]:
        return value[1:-1]
    return None


def _handler_name(node, source: bytes) -> str:
    expression = _raw(node, source).strip()
    if not re.fullmatch(
        r"[A-Za-z_$][\w$]*(?:(?:\.|::|->)[A-Za-z_$][\w$]*)*",
        expression,
    ):
        return ""
    match = re.search(r"([A-Za-z_$][\w$]*)$", expression)
    return match.group(1) if match else ""


def _python_route(node, source: bytes, function_node) -> RouteEvidence | None:
    expression = _raw(node, source)
    match = re.search(
        r"(?:^|[.@])(?P<verb>get|post|put|patch|delete|head|options|route|api_route)"
        r"\s*\(\s*(?:(?:path|rule|value)\s*=\s*)?(?P<quote>['\"])(?P<path>.*?)\2",
        expression,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return None
    method = match.group("verb").upper()
    if method in {"ROUTE", "API_ROUTE"}:
        methods = re.search(r"\bmethods\s*=\s*\[\s*['\"]([A-Za-z]+)", expression, re.IGNORECASE)
        method = methods.group(1).upper() if methods else "HTTP"
    handler = _name_node(function_node)
    if handler is None:
        return None
    return RouteEvidence(
        method=method,
        path=match.group("path"),
        handler_name=_raw(handler, source),
        handler_start_byte=function_node.start_byte,
        start_line=node.start_point.row + 1,
        start_byte=node.start_byte,
        excerpt=expression[:400],
        convention="Python route decorator convention",
    )


def _route_call(node, source: bytes, language_id: str) -> RouteEvidence | None:
    target = node.child_by_field_name("function")
    if target is None:
        target = next(iter(node.named_children), None)
    if target is None:
        return None
    target_expression = _raw(target, source).strip()
    method_match = re.search(r"(?:\.|::)([A-Za-z]+)$", target_expression)
    if not method_match:
        return None
    method_name = method_match.group(1)
    lowered_method = method_name.lower()
    receiver = target_expression[:method_match.start()].lower()

    if language_id in {"javascript", "typescript", "tsx"}:
        if lowered_method not in HTTP_METHODS or not re.search(
            r"(?:^|\.)(?:app|router|server|fastify|r|engine|api)$", receiver
        ):
            return None
        method = lowered_method.upper()
        convention = "JavaScript/TypeScript app/router method convention"
    elif language_id == "go":
        if method_name == "HandleFunc":
            method = "HTTP"
            convention = "Go net/http HandleFunc convention"
        elif method_name.upper() in {item.upper() for item in HTTP_METHODS}:
            method = method_name.upper()
            convention = "Go router method convention"
        else:
            return None
    else:
        return None

    arguments = _arguments_node(node)
    if arguments is None:
        return None
    values = arguments.named_children
    if len(values) < 2:
        return None
    path = _string_value(values[0], source)
    handler_name = _handler_name(values[-1], source)
    if path is None or not handler_name:
        return None
    return RouteEvidence(
        method=method,
        path=path,
        handler_name=handler_name,
        handler_start_byte=None,
        start_line=node.start_point.row + 1,
        start_byte=node.start_byte,
        excerpt=_raw(node, source)[:400],
        convention=convention,
    )


def _java_mapping_routes(node, source: bytes, handler_name: str, handler_start: int) -> list[RouteEvidence]:
    result: list[RouteEvidence] = []
    stack = list(node.named_children)
    while stack:
        candidate = stack.pop()
        if candidate.type == "annotation":
            expression = _raw(candidate, source)
            match = re.search(
                r"@(?:[\w.]+\.)?(GetMapping|PostMapping|PutMapping|PatchMapping|DeleteMapping|RequestMapping)"
                r"\b(?:\s*\(\s*(?:(?:value|path)\s*=\s*)?(['\"])(.*?)\2)?",
                expression,
                re.DOTALL,
            )
            if match:
                method = ROUTE_ANNOTATION_METHODS[match.group(1)]
                if match.group(1) == "RequestMapping":
                    method_match = re.search(r"\bmethod\s*=\s*(?:RequestMethod\.)?([A-Z]+)", expression)
                    method = method_match.group(1) if method_match else "HTTP"
                result.append(
                    RouteEvidence(
                        method=method,
                        path=match.group(3) or "",
                        handler_name=handler_name,
                        handler_start_byte=handler_start,
                        start_line=candidate.start_point.row + 1,
                        start_byte=candidate.start_byte,
                        excerpt=expression[:400],
                        convention="Java/Kotlin Spring mapping annotation",
                    )
                )
        else:
            stack.extend(candidate.named_children)
    return result


def extract_flow_evidence(root, source: bytes, language_id: str) -> tuple[
    tuple[FlowSymbolEvidence, ...],
    tuple[CallEvidence, ...],
    tuple[RouteEvidence, ...],
    bool,
]:
    symbols: list[FlowSymbolEvidence] = []
    calls: list[CallEvidence] = []
    routes: list[RouteEvidence] = []
    symbol_by_key: dict[int, FlowSymbolEvidence] = {}
    call_node_types = CALL_NODE_TYPES.get(language_id, frozenset())
    stack = [(root, None)]
    visited = 0
    while (
        stack
        and visited < 200_000
        and len(symbols) < 2_000
        and len(calls) < 2_000
        and len(routes) < 1_000
    ):
        node, enclosing_key = stack.pop()
        visited += 1
        current_key = enclosing_key
        function_kind = _function_kind(node.type)
        if function_kind:
            name_node = _name_node(node)
            name = _raw(name_node, source) if name_node is not None else ""
            if name and name != "<anonymous>":
                symbol = FlowSymbolEvidence(
                    key=node.start_byte,
                    kind=function_kind,
                    name=name,
                    start_line=node.start_point.row + 1,
                    end_line=node.end_point.row + 1,
                    start_byte=node.start_byte,
                    end_byte=node.end_byte,
                    excerpt=_raw(node, source)[:400],
                )
                symbols.append(symbol)
                symbol_by_key[symbol.key] = symbol
                current_key = symbol.key
                if language_id in {"java", "kotlin"}:
                    routes.extend(_java_mapping_routes(node, source, name, node.start_byte))
            else:
                current_key = None

        if language_id == "python" and node.type == "decorated_definition":
            definition = next(
                (child for child in node.named_children if _function_kind(child.type)),
                None,
            )
            if definition is not None:
                decorators = [child for child in node.named_children if child.type == "decorator"]
                for decorator in decorators:
                    route = _python_route(decorator, source, definition)
                    if route:
                        routes.append(route)

        if node.type in call_node_types and current_key is not None:
            target_name = _call_target(node, source)
            caller = symbol_by_key.get(current_key)
            if target_name and caller:
                calls.append(
                    CallEvidence(
                        caller_key=current_key,
                        caller_name=caller.name,
                        target_name=target_name,
                        start_line=node.start_point.row + 1,
                        start_byte=node.start_byte,
                        excerpt=_raw(node, source)[:300],
                    )
                )

        if language_id in {"javascript", "typescript", "tsx", "go"} and node.type in call_node_types:
            route = _route_call(node, source, language_id)
            if route:
                routes.append(route)

        stack.extend((child, current_key) for child in reversed(node.children))

    truncated = bool(stack) or len(symbols) == 2_000 or len(calls) == 2_000 or len(routes) == 1_000
    return tuple(symbols), tuple(calls), tuple(routes), truncated


def flow_capability(language_id: str) -> dict[str, object]:
    supports_calls = language_id in CALL_NODE_TYPES
    return {
        "call_extraction": supports_calls,
        "call_target_resolution": (
            "unique same-language symbol name candidate" if supports_calls else "not-supported"
        ),
        "route_patterns": list(ROUTE_PATTERNS.get(language_id, ())),
    }
