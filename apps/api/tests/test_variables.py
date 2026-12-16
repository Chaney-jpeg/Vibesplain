import pytest
from fastapi.testclient import TestClient

from vibesplain.analysis import variables
from vibesplain.analysis.parser import language_capabilities, parse_source
from vibesplain.analysis.repository import analyze_files
from vibesplain.main import app


def _edges(graph: dict[str, object]) -> set[tuple[str, str, str]]:
    """(source name@path, target name@path, label) for readable assertions."""

    def name(node_id: str) -> str:
        _, path, _, variable = node_id.split(":", 3)
        return f"{variable}@{path}"

    return {
        (name(str(edge["source"])), name(str(edge["target"])), str(edge["label"]))
        for edge in graph["variable_edges"]  # type: ignore[union-attr]
    }


def test_python_assignments_parameters_and_returns_are_extracted() -> None:
    result = parse_source(
        "mod.py",
        "def f(self, a, b: int = 2, *rest):\n    x, y = a, b\n    for i in rest:\n        pass\n    return x\n",
    )
    evidence = result.variables
    by_name = {item.name: item for item in evidence.definitions}

    assert {"a", "b", "rest", "x", "y", "i"} <= set(by_name)
    assert "self" not in by_name
    assert [by_name[n].param_index for n in ("a", "b", "rest")] == [0, 1, 2]
    assert by_name["x"].reads == ("a", "b")
    assert by_name["i"].reads == ("rest",)
    assert evidence.returns[0].reads == ("x",)
    assert not evidence.truncated


def test_javascript_arrow_functions_destructuring_and_implicit_returns() -> None:
    result = parse_source(
        "mod.ts",
        "const add = (a: number, { b, c }) => a + b;\nconst total = add(1, 2);\nfunction g(x) { let y = x; y += 1; return y; }\n",
    )
    evidence = result.variables
    by_name = {item.name: item for item in evidence.definitions}

    assert {scope.name for scope in evidence.scopes} == {"add", "g"}
    assert by_name["b"].param_index == by_name["c"].param_index == 1
    assert by_name["total"].calls == ("add",)
    assert evidence.returns[0].reads == ("a", "b")  # arrow expression body is an implicit return


def test_reads_exclude_attribute_names_keyword_names_and_callees() -> None:
    result = parse_source("mod.py", "def f(user, pw):\n    ok = user.check(pw, strict=flag).value\n")
    definition = next(item for item in result.variables.definitions if item.name == "ok")

    assert definition.reads == ("user", "pw", "flag")
    assert definition.calls == ("check",)


def test_binding_does_not_read_itself_when_reassigned_from_call() -> None:
    graph = analyze_files(
        [("a.py", "x = 1\nx = f(x)\n\ndef f(v):\n    return v\n")],
        source_kind="upload",
        source_label="t",
    )
    edges = _edges(graph)
    x_ids = sorted(str(node["id"]) for node in graph["variable_nodes"] if node["data"]["title"] == "x")  # type: ignore[index]
    derives = [e for e in graph["variable_edges"] if e["label"] == "derives from"]  # type: ignore[union-attr]

    # Two distinct bindings: the first ``x`` feeds the second; the second never feeds itself.
    assert len(x_ids) == 2
    assert [(e["source"], e["target"]) for e in derives] == [(x_ids[0], x_ids[1])]
    assert ("x@a.py", "v@a.py", "passes to f()") in edges


def test_cross_file_flow_through_arguments_returns_and_imported_names() -> None:
    graph = analyze_files(
        [
            ("pkg/config.py", "TIMEOUT = 30\n"),
            ("pkg/users.py", "def find(email, limit):\n    row = email.strip()\n    return row\n"),
            (
                "pkg/auth.py",
                (
                    "from .config import TIMEOUT\nfrom .users import find\n\n"
                    "def login(email):\n    addr = email.lower()\n    user = find(addr, TIMEOUT)\n    return user\n"
                ),
            ),
        ],
        source_kind="upload",
        source_label="t",
    )
    edges = _edges(graph)

    assert ("addr@pkg/auth.py", "email@pkg/users.py", "passes to find()") in edges
    assert ("TIMEOUT@pkg/config.py", "limit@pkg/users.py", "passes to find()") in edges
    assert ("row@pkg/users.py", "user@pkg/auth.py", "returned by find()") in edges
    assert ("TIMEOUT@pkg/config.py", "user@pkg/auth.py", "imported value") in edges
    cross_file = [
        edge for edge in graph["variable_edges"]  # type: ignore[union-attr]
        if "cross-file" in str(edge["data"]["authority"]) or "import" in str(edge["data"]["authority"]).lower()
    ]
    assert cross_file
    assert "cross-file" in str(graph["variable_coverage"])
    assert graph["execution_observed"] is False


def test_typescript_cross_file_argument_flow() -> None:
    graph = analyze_files(
        [
            ("web/cfg.ts", "export const TIMEOUT = 5;\n"),
            (
                "web/form.ts",
                (
                    "import { TIMEOUT } from './cfg';\n"
                    "function send(payload, t) { const out = payload + t; return out; }\n"
                    "export const submit = (email: string) => send(email, TIMEOUT);\n"
                ),
            ),
        ],
        source_kind="upload",
        source_label="t",
    )
    edges = _edges(graph)

    assert ("TIMEOUT@web/cfg.ts", "t@web/form.ts", "passes to send()") in edges
    assert ("email@web/form.ts", "payload@web/form.ts", "passes to send()") in edges
    assert ("payload@web/form.ts", "out@web/form.ts", "derives from") in edges


def test_ambiguous_function_names_are_not_linked() -> None:
    graph = analyze_files(
        [
            ("a.py", "def run(p):\n    return p\n"),
            ("b.py", "def run(q):\n    return q\n"),
            ("c.py", "def go(v):\n    run(v)\n"),
        ],
        source_kind="upload",
        source_label="t",
    )

    assert not any(label.startswith("passes to") for _, _, label in _edges(graph))


def test_unsupported_languages_report_no_variable_evidence() -> None:
    graph = analyze_files([("Main.java", "class A { void f(int a) { int b = a; } }\n")], source_kind="upload", source_label="t")

    assert graph["variable_nodes"] == []
    assert graph["variable_edges"] == []
    assert "No variable flow evidence" in str(graph["variable_coverage"])


def test_per_file_binding_limit_marks_truncation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(variables, "MAX_VARIABLES_PER_FILE", 5)
    source = "\n".join(f"v{i} = {i}" for i in range(20)) + "\n"
    result = parse_source("big.py", source)

    assert len(result.variables.definitions) == 5
    assert result.variables.truncated
    assert any("Variable extraction" in item for item in result.limitations)


def test_graph_node_and_edge_caps_are_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    from vibesplain.analysis import variable_graph

    monkeypatch.setattr(variable_graph, "MAX_VARIABLE_EDGES", 3)
    source = "a = 1\n" + "\n".join(f"b{i} = a" for i in range(10)) + "\n"
    graph = analyze_files([("m.py", source)], source_kind="upload", source_label="t")

    assert len(graph["variable_edges"]) == 3
    assert graph["variable_evidence_truncated"] is True


def test_variable_nodes_have_required_shape_and_unique_ids() -> None:
    graph = analyze_files(
        [("m.py", "def f(a):\n    b = a\n    return b\n")], source_kind="upload", source_label="t"
    )
    ids = [node["id"] for node in graph["variable_nodes"]]  # type: ignore[union-attr]
    node = graph["variable_nodes"][0]  # type: ignore[index]

    assert len(ids) == len(set(ids)) == 2
    assert node["data"]["graph_layer"] == "variable"
    assert node["data"]["path"] == "m.py"
    assert node["data"]["variable_scope"] == "f"
    edge_ids = [edge["id"] for edge in graph["variable_edges"]]  # type: ignore[union-attr]
    assert len(edge_ids) == len(set(edge_ids))
    assert all(edge["source"] in ids and edge["target"] in ids for edge in graph["variable_edges"])  # type: ignore[union-attr]


def test_files_endpoint_and_capabilities_expose_variable_analysis() -> None:
    client = TestClient(app)
    response = client.post(
        "/api/v1/analysis/files",
        json={"label": "v", "files": [{"path": "m.py", "content": "def f(a):\n    b = a\n    return b\n"}]},
    )

    assert response.status_code == 200
    body = response.json()
    assert len(body["variable_edges"]) == 1
    assert body["variable_bindings_total"] == 2
    assert variables.variable_capability("python") != "not implemented"
    assert variables.variable_capability("go") == "not implemented"
    python = next(item for item in language_capabilities() if item["id"] == "python")
    assert python["variables"] == variables.variable_capability("python")
