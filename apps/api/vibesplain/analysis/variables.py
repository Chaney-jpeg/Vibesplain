"""Bounded syntax evidence for static variable data-flow candidates.

The extractor records, per file, where names are bound (assignments, declarators,
parameters, loop targets), which names and callees each binding reads, call-site
arguments and returned names. Linking those facts across files is done separately in
``variable_graph``. Everything here is a syntactic approximation: attribute/property
flows, aliasing, reflection, dynamic dispatch and runtime values are not modeled.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

MAX_VARIABLE_WALK_NODES = 200_000
MAX_VARIABLES_PER_FILE = 1_500
MAX_CALLS_PER_FILE = 1_500
MAX_RETURNS_PER_FILE = 1_000
MAX_SCOPES_PER_FILE = 1_000
MAX_READS_PER_BINDING = 16
MODULE_SCOPE = -1

VARIABLE_LANGUAGES = frozenset({"python", "javascript", "typescript", "tsx"})
_JS_LANGUAGES = frozenset({"javascript", "typescript", "tsx"})
_SELF_NAMES = frozenset({"self", "cls"})

_FUNCTION_TYPES = {
    "python": frozenset({"function_definition"}),
    "javascript": frozenset(
        {"function_declaration", "generator_function_declaration", "method_definition",
         "arrow_function", "function_expression", "function"}
    ),
}
_FUNCTION_TYPES["typescript"] = _FUNCTION_TYPES["tsx"] = _FUNCTION_TYPES["javascript"]
_NESTED_FUNCTION_TYPES = frozenset({"lambda", "arrow_function", "function_expression", "function"})
_CALL_TYPES = frozenset({"call", "call_expression"})
_IDENTIFIER_TYPES = frozenset({"identifier", "shorthand_property_identifier"})
_BINDING_IDENTIFIERS = frozenset({"identifier", "shorthand_property_identifier_pattern"})


def variable_capability(language_id: str) -> str:
    if language_id in VARIABLE_LANGUAGES:
        return "assignments, parameters, arguments and returns (static candidates)"
    return "not implemented"


@dataclass(frozen=True, slots=True)
class ScopeEvidence:
    key: int
    name: str
    parent_key: int

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class VariableDef:
    key: int
    name: str
    kind: str  # "variable" | "parameter"
    order: int  # byte offset after which the binding is visible to later reads
    scope_key: int
    scope_name: str
    start_line: int
    end_line: int
    excerpt: str
    reads: tuple[str, ...]
    calls: tuple[str, ...]
    param_index: int | None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class VariableCall:
    scope_key: int
    callee: str
    start_line: int
    start_byte: int
    excerpt: str
    # (position index or keyword name, names read by that argument)
    args: tuple[tuple[int | str, tuple[str, ...]], ...]

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class VariableReturn:
    scope_key: int
    start_line: int
    start_byte: int
    excerpt: str
    reads: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class VariableEvidence:
    scopes: tuple[ScopeEvidence, ...]
    definitions: tuple[VariableDef, ...]
    calls: tuple[VariableCall, ...]
    returns: tuple[VariableReturn, ...]
    truncated: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "scopes": [item.to_dict() for item in self.scopes],
            "definitions": [item.to_dict() for item in self.definitions],
            "calls": [item.to_dict() for item in self.calls],
            "returns": [item.to_dict() for item in self.returns],
            "truncated": self.truncated,
        }


EMPTY_VARIABLE_EVIDENCE = VariableEvidence((), (), (), (), False)


def _raw(node, source: bytes, limit: int | None = None) -> str:
    end = node.end_byte if limit is None else min(node.end_byte, node.start_byte + limit)
    return source[node.start_byte:end].decode("utf-8", errors="replace")


def _last_identifier(node, source: bytes) -> str:
    """Final identifier of a callee expression such as ``a.b.c`` -> ``c``."""
    if node is None:
        return ""
    if node.type in {"identifier", "property_identifier"}:
        return _raw(node, source)
    for field in ("attribute", "property"):
        child = node.child_by_field_name(field)
        if child is not None:
            return _raw(child, source) if child.type in {"identifier", "property_identifier"} else ""
    return ""


def _collect_reads(node, source: bytes) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Names read and callees invoked inside an expression (bounded, order-preserving)."""
    reads: dict[str, None] = {}
    calls: dict[str, None] = {}
    if node is None:
        return (), ()
    stack = [node]
    visited = 0
    while stack and visited < 2_000 and len(reads) < MAX_READS_PER_BINDING:
        current = stack.pop()
        visited += 1
        kind = current.type
        if kind in _NESTED_FUNCTION_TYPES:
            continue
        if kind in _IDENTIFIER_TYPES:
            reads.setdefault(_raw(current, source), None)
            continue
        if kind in _CALL_TYPES:
            target = current.child_by_field_name("function")
            name = _last_identifier(target, source)
            if name:
                calls.setdefault(name, None)
            arguments = current.child_by_field_name("arguments")
            if arguments is not None:
                stack.extend(reversed(arguments.named_children))
            if target is not None and target.type in {"attribute", "member_expression"}:
                owner = target.child_by_field_name("object")
                if owner is not None:
                    stack.append(owner)  # pushed last so the receiver is read first
            continue
        if kind in {"attribute", "member_expression"}:
            owner = current.child_by_field_name("object")
            if owner is not None:
                stack.append(owner)
            continue
        if kind == "keyword_argument":
            value = current.child_by_field_name("value")
            if value is not None:
                stack.append(value)
            continue
        if kind == "pair":
            value = current.child_by_field_name("value")
            if value is not None:
                stack.append(value)
            continue
        stack.extend(reversed(current.named_children))
    return tuple(reads), tuple(calls)


def _bound_names(node, source: bytes) -> list[str]:
    """Identifiers bound by an assignment target / destructuring pattern."""
    if node is None:
        return []
    if node.type in _BINDING_IDENTIFIERS:
        return [_raw(node, source)]
    if node.type in {
        "pattern_list", "tuple_pattern", "list_pattern", "object_pattern", "array_pattern",
        "assignment_pattern", "rest_pattern", "list_splat_pattern", "pair_pattern",
    }:
        names: list[str] = []
        for child in node.named_children:
            if node.type in {"assignment_pattern"} and child is not node.named_children[0]:
                continue
            if node.type == "pair_pattern" and child is not node.named_children[-1]:
                continue
            names.extend(_bound_names(child, source))
        return names
    return []


def _python_parameters(function_node, source: bytes) -> list[tuple[str, int]]:
    params = function_node.child_by_field_name("parameters")
    if params is None:
        return []
    result: list[tuple[str, int]] = []
    for child in params.named_children:
        if child.type == "identifier":
            name = _raw(child, source)
        elif child.type in {"typed_parameter", "default_parameter", "typed_default_parameter"}:
            named = child.child_by_field_name("name") or next(iter(child.named_children), None)
            names = _bound_names(named, source)
            name = names[0] if names else ""
        elif child.type in {"list_splat_pattern", "dictionary_splat_pattern"}:
            names = _bound_names(child, source)
            name = names[0] if names else ""
        else:
            continue
        if name and name not in _SELF_NAMES:
            result.append((name, len(result)))
    return result


def _js_parameters(function_node, source: bytes) -> list[tuple[str, int]]:
    result: list[tuple[str, int]] = []
    single = function_node.child_by_field_name("parameter")
    if single is not None:
        return [(_raw(single, source), 0)] if single.type == "identifier" else []
    params = function_node.child_by_field_name("parameters")
    if params is None:
        return []
    for index, child in enumerate(params.named_children):
        pattern = child.child_by_field_name("pattern") if child.type in {
            "required_parameter", "optional_parameter"
        } else child
        for name in _bound_names(pattern, source):
            result.append((name, index))
    return result


def _function_name(node, source: bytes, pending: dict[int, str]) -> str:
    if node.start_byte in pending:
        return pending[node.start_byte]
    name = node.child_by_field_name("name")
    return _raw(name, source) if name is not None else "<anonymous>"


def extract_variable_evidence(root, source: bytes, language_id: str) -> VariableEvidence:
    """Walk a syntax tree iteratively and collect bounded variable evidence."""
    if language_id not in VARIABLE_LANGUAGES:
        return EMPTY_VARIABLE_EVIDENCE
    is_js = language_id in _JS_LANGUAGES
    function_types = _FUNCTION_TYPES[language_id]

    scopes: list[ScopeEvidence] = []
    definitions: list[VariableDef] = []
    calls: list[VariableCall] = []
    returns: list[VariableReturn] = []
    pending_names: dict[int, str] = {}
    truncated = False

    def add_definition(name_node_or_text, node, name: str, scope_key: int, scope_name: str,
                       kind: str, reads, calls_in, param_index=None, order: int | None = None) -> None:
        nonlocal truncated
        if len(definitions) >= MAX_VARIABLES_PER_FILE:
            truncated = True
            return
        key = name_node_or_text.start_byte if name_node_or_text is not None else node.start_byte
        definitions.append(VariableDef(
            key=key, name=name, kind=kind,
            order=node.end_byte if order is None else order, scope_key=scope_key, scope_name=scope_name,
            start_line=node.start_point.row + 1, end_line=node.end_point.row + 1,
            excerpt=_raw(node, source, 240), reads=reads, calls=calls_in, param_index=param_index,
        ))

    def bind_targets(target, value, statement, scope_key: int, scope_name: str,
                     extra_read: str = "", order: int | None = None) -> None:
        names = _bound_names(target, source)
        if not names:
            return
        reads, called = _collect_reads(value, source)
        if extra_read and extra_read not in reads:
            reads = (extra_read, *reads)[:MAX_READS_PER_BINDING]
        for name in names:
            add_definition(target, statement, name, scope_key, scope_name, "variable", reads, called,
                           order=order)

    stack: list[tuple[object, int, str]] = [(root, MODULE_SCOPE, "<module>")]
    visited = 0
    while stack:
        if visited >= MAX_VARIABLE_WALK_NODES:
            truncated = True
            break
        node, scope_key, scope_name = stack.pop()
        visited += 1
        kind = node.type
        child_scope = (scope_key, scope_name)

        if kind in function_types:
            name = _function_name(node, source, pending_names)
            if len(scopes) >= MAX_SCOPES_PER_FILE:
                truncated = True
            else:
                scopes.append(ScopeEvidence(node.start_byte, name, scope_key))
            child_scope = (node.start_byte, name)
            parameters = _js_parameters(node, source) if is_js else _python_parameters(node, source)
            for param_name, index in parameters:
                add_definition(None, node, param_name, node.start_byte, name, "parameter", (), (), index,
                               order=node.start_byte)
            if is_js:
                body = node.child_by_field_name("body")
                if body is not None and body.type != "statement_block":
                    reads, _ = _collect_reads(body, source)
                    if len(returns) < MAX_RETURNS_PER_FILE:
                        returns.append(VariableReturn(
                            node.start_byte, body.start_point.row + 1, body.start_byte,
                            _raw(body, source, 240), reads,
                        ))
                    else:
                        truncated = True
        elif kind == "assignment" or kind == "assignment_expression":
            bind_targets(node.child_by_field_name("left"), node.child_by_field_name("right"),
                         node, scope_key, scope_name)
        elif kind in {"augmented_assignment", "augmented_assignment_expression"}:
            left = node.child_by_field_name("left")
            names = _bound_names(left, source)
            bind_targets(left, node.child_by_field_name("right"), node, scope_key, scope_name,
                         extra_read=names[0] if names else "")
        elif kind == "for_statement" and not is_js:
            iterable = node.child_by_field_name("right")
            bind_targets(node.child_by_field_name("left"), iterable, node, scope_key, scope_name,
                         order=iterable.end_byte if iterable is not None else None)
        elif kind == "variable_declarator" and is_js:
            value = node.child_by_field_name("value")
            if value is not None and value.type in _NESTED_FUNCTION_TYPES:
                name_node = node.child_by_field_name("name")
                if name_node is not None and name_node.type == "identifier":
                    pending_names[value.start_byte] = _raw(name_node, source)
            elif value is not None:
                bind_targets(node.child_by_field_name("name"), value, node, scope_key, scope_name)
        elif kind == "return_statement":
            if len(returns) >= MAX_RETURNS_PER_FILE:
                truncated = True
            else:
                reads, _ = _collect_reads(next(iter(node.named_children), None), source)
                returns.append(VariableReturn(
                    scope_key, node.start_point.row + 1, node.start_byte, _raw(node, source, 240), reads,
                ))
        elif kind in _CALL_TYPES:
            callee = _last_identifier(node.child_by_field_name("function"), source)
            arguments = node.child_by_field_name("arguments")
            if callee and arguments is not None:
                if len(calls) >= MAX_CALLS_PER_FILE:
                    truncated = True
                else:
                    collected: list[tuple[int | str, tuple[str, ...]]] = []
                    for position, argument in enumerate(arguments.named_children):
                        if argument.type in {"list_splat", "dictionary_splat", "spread_element"}:
                            break
                        if argument.type == "keyword_argument":
                            key_node = argument.child_by_field_name("name")
                            reads, _ = _collect_reads(argument.child_by_field_name("value"), source)
                            label: int | str = _raw(key_node, source) if key_node is not None else position
                        else:
                            reads, _ = _collect_reads(argument, source)
                            label = position
                        if reads:
                            collected.append((label, reads))
                    if collected:
                        calls.append(VariableCall(
                            scope_key, callee, node.start_point.row + 1, node.start_byte,
                            _raw(node, source, 240), tuple(collected),
                        ))

        for child in reversed(node.children):
            if child.is_named:
                stack.append((child, child_scope[0], child_scope[1]))

    return VariableEvidence(
        scopes=tuple(scopes), definitions=tuple(definitions), calls=tuple(calls),
        returns=tuple(returns), truncated=truncated,
    )
