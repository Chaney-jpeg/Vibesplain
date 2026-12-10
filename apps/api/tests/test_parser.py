import pytest
from tree_sitter import Point

from vibesplain.analysis import parser


def test_parser_stops_after_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    class SlowParser:
        language: object

        def parse(self, read_source, *, progress_callback):
            assert read_source(0, Point(0, 0)) == b"x = 1"
            assert read_source(5, Point(0, 5)) == b""
            assert progress_callback(0, False) is True

    times = iter((0.0, float(parser.MAX_PARSE_SECONDS + 1)))
    monkeypatch.setattr(parser, "get_language_cache_only", lambda grammar: object())
    monkeypatch.setattr(parser, "Parser", SlowParser)
    monkeypatch.setattr(parser, "monotonic", lambda: next(times))

    with pytest.raises(parser.ParserUnavailableError, match="time limit"):
        parser.parse_source("example.py", "x = 1")


@pytest.mark.parametrize(
    ("path", "content", "handler", "method", "route_path", "callee"),
    [
        (
            "routes.py",
            (
                'from fastapi import APIRouter\nrouter = APIRouter()\n'
                '@router.post("")\nasync def process_chat():\n    return await helper()\n'
                "async def helper():\n    return None\n"
            ),
            "process_chat",
            "POST",
            "",
            "helper",
        ),
        (
            "flows.rs",
            "fn handler() { helper(); }\nfn helper() {}\n",
            "",
            "",
            "",
            "helper",
        ),
        (
            "flows.cs",
            "class Service { void Handler() { Helper(); } void Helper() {} }\n",
            "",
            "",
            "",
            "Helper",
        ),
        (
            "flows.php",
            "<?php function handler() { helper(); } function helper() {}\n",
            "",
            "",
            "",
            "helper",
        ),
        (
            "flows.swift",
            "func handler() { helper() }\nfunc helper() {}\n",
            "",
            "",
            "",
            "helper",
        ),
        (
            "Controller.kt",
            'class Controller { @PostMapping("/chat") fun processChat() { helper() } fun helper() {} }',
            "processChat",
            "POST",
            "/chat",
            "helper",
        ),
        (
            "routes.ts",
            (
                'const app = express();\nfunction handler() { helper(); }\n'
                'function helper() {}\napp.post("/chat", handler);\n'
            ),
            "handler",
            "POST",
            "/chat",
            "helper",
        ),
        (
            "Controller.java",
            (
                'class Controller { @PostMapping("/chat") void processChat() { helper(); } '
                "void helper() {} }"
            ),
            "processChat",
            "POST",
            "/chat",
            "helper",
        ),
        (
            "routes.go",
            (
                'func handler() {}\nfunc helper() {}\n'
                'func setup() { router.POST("/chat", handler); helper() }\n'
            ),
            "handler",
            "POST",
            "/chat",
            "helper",
        ),
    ],
)
def test_parser_extracts_static_routes_and_calls_across_languages(
    path: str,
    content: str,
    handler: str,
    method: str,
    route_path: str,
    callee: str,
) -> None:
    try:
        result = parser.parse_source(path, content)
    except parser.ParserUnavailableError as error:
        pytest.skip(str(error))

    if handler:
        route = next(route for route in result.routes if route.handler_name == handler)
        assert (route.method, route.path) == (method, route_path)
    assert any(call.target_name == callee for call in result.calls)


def test_language_capabilities_report_flow_patterns_per_language() -> None:
    capabilities = {item["id"]: item for item in parser.language_capabilities()}

    assert capabilities["python"]["flows"]["call_extraction"] is True
    assert capabilities["python"]["flows"]["route_patterns"]
    assert capabilities["typescript"]["flows"]["call_extraction"] is True
    assert capabilities["java"]["flows"]["route_patterns"]
    assert capabilities["go"]["flows"]["route_patterns"]
    assert capabilities["sql"]["flows"]["call_extraction"] is False
