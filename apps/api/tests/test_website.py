import email.message
import io
import socket
from typing import Self

import pytest

from vibesplain.analysis import website


@pytest.mark.parametrize("url", ["https://example.com:8443/", "http://example.com:443/"])
def test_website_inspection_rejects_nonstandard_ports(url: str) -> None:
    with pytest.raises(ValueError, match="standard HTTP or HTTPS ports"):
        website._validate_public_http_url(url)


def test_inline_script_bytes_do_not_count_page_text() -> None:
    page = website._PageMarkup("https://example.com/")
    page.feed(
        "<script>const loaded = true;</script>"
        "<p>This visible page text is not part of an inline script.</p>"
    )

    assert page.inline_script_bytes == len("const loaded = true;")
    assert page.text_fragments == ["This visible page text is not part of an inline script."]


def test_public_url_validation_accepts_public_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    def public_address(*args: object, **kwargs: object) -> list[tuple[object, ...]]:
        return [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                socket.IPPROTO_TCP,
                "",
                ("93.184.216.34", 443),
            )
        ]

    monkeypatch.setattr(website.socket, "getaddrinfo", public_address)

    normalized, host = website._validate_public_http_url("https://example.com")

    assert normalized == "https://example.com/"
    assert host == "example.com"


def test_inspection_returns_markup_only_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    markup = (
        "<h1>Public page title</h1>"
        "<script src='/app.js'></script>"
        "<script>const loaded = true;</script>"
        "<a href='/about'>About this public page</a>"
        "<p>This visible paragraph is long enough to appear in the page preview.</p>"
    )
    headers = email.message.Message()
    headers["Content-Type"] = "text/html; charset=utf-8"

    class Response(io.BytesIO):
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            self.close()

        def __init__(self) -> None:
            super().__init__(markup.encode())
            self.headers = headers

    class Opener:
        def open(self, request: object, timeout: int) -> Response:
            return Response()

    monkeypatch.setattr(website, "_validate_public_http_url", lambda url: (url, "example.com"))
    monkeypatch.setattr(website, "build_opener", lambda handler: Opener())

    graph = website.inspect_website("https://example.com")

    assert graph["source"]["kind"] == "website"
    assert graph["page_facts"]["heading_count"] == 1
    assert graph["page_facts"]["script_reference_count"] == 1
    assert graph["page_facts"]["same_origin_link_count"] == 1
    assert len(graph["nodes"]) == 3
    assert graph["execution_observed"] is False
    assert "scripts were not executed" in graph["coverage"]
