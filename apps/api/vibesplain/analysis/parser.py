"""Size-bounded, syntax-only parsing with stable source evidence."""

from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath
from time import monotonic

from tree_sitter import Parser, Point
from tree_sitter_language_pack import CacheMissError, LanguageNotFoundError, get_language_cache_only

from vibesplain.analysis.flows import (
    CallEvidence,
    FlowSymbolEvidence,
    RouteEvidence,
    extract_flow_evidence,
    flow_capability,
)
from vibesplain.analysis.variables import (
    EMPTY_VARIABLE_EVIDENCE,
    VariableEvidence,
    extract_variable_evidence,
    variable_capability,
)
from vibesplain.languages.catalog import LanguageSpec, detect_language

MAX_SOURCE_BYTES = 1_000_000
MAX_TREE_NODES = 200_000
MAX_PARSE_SECONDS = 5
PARSE_READ_CHUNK_BYTES = 64_000

DECLARATION_HINTS = (
    "function_definition",
    "function_declaration",
    "function_item",
    "method_definition",
    "method_declaration",
    "class_definition",
    "class_declaration",
    "interface_declaration",
    "struct_item",
    "struct_declaration",
    "enum_item",
    "enum_declaration",
    "trait_item",
    "type_declaration",
    "type_definition",
    "module_definition",
    "namespace_definition",
)
IMPORT_HINTS = (
    "import_statement",
    "import_declaration",
    "import_from_statement",
    "use_declaration",
    "include_statement",
    "preproc_include",
    "package_clause",
    "using_directive",
)
NAME_NODE_TYPES = {"identifier", "type_identifier", "field_identifier", "name", "constant"}


@dataclass(frozen=True, slots=True)
class SymbolEvidence:
    kind: str
    name: str
    start_line: int
    end_line: int
    start_byte: int
    end_byte: int
    excerpt: str


@dataclass(frozen=True, slots=True)
class ImportEvidence:
    expression: str
    start_line: int
    end_line: int
    start_byte: int
    end_byte: int


@dataclass(frozen=True, slots=True)
class ParseResult:
    path: str
    language: str
    category: str
    parse_status: str
    syntax_error_count: int
    syntax_node_count: int
    node_types: dict[str, int]
    symbols: tuple[SymbolEvidence, ...]
    imports: tuple[ImportEvidence, ...]
    flow_symbols: tuple[FlowSymbolEvidence, ...]
    calls: tuple[CallEvidence, ...]
    routes: tuple[RouteEvidence, ...]
    flow_truncated: bool
    limitations: tuple[str, ...]
    variables: VariableEvidence = EMPTY_VARIABLE_EVIDENCE

    def to_dict(self) -> dict[str, object]:
        return {
            **asdict(self),
            "symbols": [asdict(symbol) for symbol in self.symbols],
            "imports": [asdict(item) for item in self.imports],
            "flow_symbols": [item.to_dict() for item in self.flow_symbols],
            "calls": [item.to_dict() for item in self.calls],
            "routes": [item.to_dict() for item in self.routes],
            "variables": self.variables.to_dict(),
        }


class UnsupportedLanguageError(ValueError):
    pass


class ParserUnavailableError(RuntimeError):
    pass


def _safe_repository_path(path: str) -> str:
    candidate = PurePosixPath(path)
    if not path or "\\" in path or "\x00" in path or candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("path must be a non-empty repository-relative path")
    return str(candidate)


def _symbol_kind(node_type: str) -> str:
    value = node_type.lower()
    for kind in ("function", "method", "class", "interface", "struct", "enum", "trait", "type", "module", "namespace"):
        if kind in value:
            return kind
    return "declaration"


def _node_name(node, source: bytes) -> str:
    name_node = node.child_by_field_name("name")
    if name_node is not None:
        return source[name_node.start_byte:name_node.end_byte].decode("utf-8", errors="replace")
    for child in node.named_children[:5]:
        if child.type in NAME_NODE_TYPES:
            return source[child.start_byte:child.end_byte].decode("utf-8", errors="replace")
    return "<anonymous>"


def parse_source(path: str, content: str) -> ParseResult:
    safe_path = _safe_repository_path(path)
    spec: LanguageSpec | None = detect_language(safe_path)
    if spec is None:
        raise UnsupportedLanguageError(f"No Vibesplain grammar is registered for {safe_path}")

    source = content.encode("utf-8")
    if len(source) > MAX_SOURCE_BYTES:
        raise ValueError(f"source file exceeds the {MAX_SOURCE_BYTES:,}-byte analysis limit")

    try:
        language = get_language_cache_only(spec.grammar)
    except (CacheMissError, LanguageNotFoundError) as exc:
        raise ParserUnavailableError(f"The packaged {spec.label} grammar is not available") from exc
    parser = Parser()
    parser.language = language

    parse_started = monotonic()
    timed_out = False

    def read_source(byte_offset: int, _position: Point) -> bytes:
        return source[byte_offset:byte_offset + PARSE_READ_CHUNK_BYTES]

    def stop_after_deadline(_byte_offset: int, _has_error: bool) -> bool:
        nonlocal timed_out
        timed_out = monotonic() - parse_started >= MAX_PARSE_SECONDS
        return timed_out

    tree = parser.parse(read_source, progress_callback=stop_after_deadline)
    if timed_out or monotonic() - parse_started >= MAX_PARSE_SECONDS:
        raise ParserUnavailableError(f"The {spec.label} parser exceeded the {MAX_PARSE_SECONDS}-second time limit")
    if tree is None:
        raise ParserUnavailableError(f"The {spec.label} parser did not return a syntax tree")

    node_counts: Counter[str] = Counter()
    declarations: list[SymbolEvidence] = []
    imports: list[ImportEvidence] = []
    stack = [tree.root_node]
    visited = 0
    syntax_error_count = 0

    while stack and visited < MAX_TREE_NODES:
        node = stack.pop()
        visited += 1
        if node.type == "ERROR" or node.is_missing:
            syntax_error_count += 1
        if node.is_named:
            node_counts[node.type] += 1
            if node.type in DECLARATION_HINTS:
                declarations.append(
                    SymbolEvidence(
                        kind=_symbol_kind(node.type),
                        name=_node_name(node, source),
                        start_line=node.start_point.row + 1,
                        end_line=node.end_point.row + 1,
                        start_byte=node.start_byte,
                        end_byte=node.end_byte,
                        excerpt=source[node.start_byte:min(node.end_byte, node.start_byte + 400)].decode("utf-8", errors="replace"),
                    )
                )
            if node.type in IMPORT_HINTS:
                imports.append(
                    ImportEvidence(
                        expression=source[node.start_byte:node.end_byte].decode("utf-8", errors="replace"),
                        start_line=node.start_point.row + 1,
                        end_line=node.end_point.row + 1,
                        start_byte=node.start_byte,
                        end_byte=node.end_byte,
                    )
                )
        stack.extend(reversed(node.children))

    truncated = bool(stack)
    has_errors = tree.root_node.has_error
    limitations = [
        "Single-file syntax parsing only: imports and call targets are not resolved in this response."
    ]
    if truncated:
        limitations.append(f"Syntax tree walk stopped at the {MAX_TREE_NODES:,}-node limit.")
    if has_errors:
        limitations.append("The syntax tree contains error or missing nodes; extracted facts may be partial.")

    flow_symbols, calls, routes, flow_truncated = extract_flow_evidence(tree.root_node, source, spec.id)
    if flow_truncated:
        limitations.append("Static flow extraction reached a per-file evidence limit; additional relations may be omitted.")

    variables = extract_variable_evidence(tree.root_node, source, spec.id)
    if variables.truncated:
        limitations.append("Variable extraction reached a per-file evidence limit; additional bindings may be omitted.")

    return ParseResult(
        path=safe_path,
        language=spec.label,
        category=spec.category,
        parse_status="partial" if has_errors or truncated else "parsed",
        syntax_error_count=syntax_error_count,
        syntax_node_count=visited,
        node_types=dict(sorted(node_counts.items())),
        symbols=tuple(declarations[:2000]),
        imports=tuple(imports[:2000]),
        flow_symbols=flow_symbols,
        calls=calls,
        routes=routes,
        flow_truncated=flow_truncated,
        limitations=tuple(limitations),
        variables=variables,
    )


def language_capabilities() -> list[dict[str, object]]:
    from tree_sitter_language_pack import get_language_cache_only

    from vibesplain.languages.catalog import LANGUAGES

    results = []
    for spec in LANGUAGES:
        try:
            get_language_cache_only(spec.grammar)
            available = True
        except (CacheMissError, LanguageNotFoundError):
            available = False
        results.append(
            {
                "id": spec.id,
                "label": spec.label,
                "category": spec.category,
                "extensions": list(spec.extensions),
                "parser_available": available,
                "structural_analysis": "syntax-and-generic-declarations" if available else "unavailable",
                "resolution": "candidate-local-imports" if available else "unavailable",
                "flows": flow_capability(spec.id),
                "variables": variable_capability(spec.id),
            }
        )
    return results
