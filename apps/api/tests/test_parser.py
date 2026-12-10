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
