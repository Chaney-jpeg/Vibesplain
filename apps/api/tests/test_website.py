import socket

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

    normalized, host, addresses = website._validate_public_http_url("https://example.com")

    assert normalized == "https://example.com/"
    assert host == "example.com"
    assert addresses == ("93.184.216.34",)


def test_public_url_validation_rejects_mixed_public_and_private_addresses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mixed_addresses(*args: object, **kwargs: object) -> list[tuple[object, ...]]:
        return [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 443)),
        ]

    monkeypatch.setattr(website.socket, "getaddrinfo", mixed_addresses)

    with pytest.raises(ValueError, match="publicly reachable"):
        website._validate_public_http_url("https://example.com")


@pytest.mark.parametrize(("scheme", "port"), [("http", 80), ("https", 443)])
def test_public_page_request_connects_to_resolved_ip(
    monkeypatch: pytest.MonkeyPatch,
    scheme: str,
    port: int,
) -> None:
    resolved_hosts: list[str] = []
    connection_addresses: list[tuple[tuple[str, int], int]] = []
    requests: list[tuple[str, str, dict[str, str]]] = []
    tls_hosts: list[str] = []

    def rebinding_resolution(host: str, *_: object, **__: object) -> list[tuple[object, ...]]:
        resolved_hosts.append(host)
        address = "93.184.216.34" if len(resolved_hosts) == 1 else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port))]

    class FakeSocket:
        def close(self) -> None:
            pass

    class FakeTLSContext:
        def wrap_socket(self, sock: FakeSocket, server_hostname: str) -> FakeSocket:
            tls_hosts.append(server_hostname)
            return sock

    class FakeResponse:
        status = 200

        def getheader(self, name: str, default: str | None = None) -> str | None:
            return "text/html; charset=utf-8" if name == "Content-Type" else default

        def read(self, limit: int) -> bytes:
            assert limit == website.MAX_PAGE_BYTES + 1
            return b"<h1>Public</h1>"

    class FakeConnection:
        def __init__(
            self,
            host: str,
            connection_port: int,
            timeout: int,
            context: FakeTLSContext | None = None,
        ) -> None:
            self.host = host
            self.port = connection_port
            self.timeout = timeout
            self.context = context
            self.sock: FakeSocket | None = None

        def request(self, method: str, target: str, headers: dict[str, str]) -> None:
            requests.append((method, target, headers))

        def getresponse(self) -> FakeResponse:
            return FakeResponse()

        def close(self) -> None:
            pass

    monkeypatch.setattr(website.socket, "getaddrinfo", rebinding_resolution)
    monkeypatch.setattr(
        website.socket,
        "create_connection",
        lambda address, timeout: (
            connection_addresses.append((address, timeout)) or FakeSocket()
        ),
    )
    monkeypatch.setattr(website.http.client, "HTTPConnection", FakeConnection)
    monkeypatch.setattr(website.http.client, "HTTPSConnection", FakeConnection)
    monkeypatch.setattr(website.ssl, "create_default_context", FakeTLSContext)

    normalized, status, location, payload = website._fetch_public_page(
        f"{scheme}://example.com/a?b=c"
    )

    assert normalized == f"{scheme}://example.com/a?b=c"
    assert status == 200
    assert location is None
    assert payload == b"<h1>Public</h1>"
    assert resolved_hosts == ["example.com"]
    assert connection_addresses == [(("93.184.216.34", port), website.REQUEST_TIMEOUT_SECONDS)]
    assert requests[0][0:2] == ("GET", "/a?b=c")
    assert requests[0][2]["Host"] == "example.com"
    assert tls_hosts == (["example.com"] if scheme == "https" else [])


def test_inspection_returns_markup_only_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    markup = (
        "<h1>Public page title</h1>"
        "<script src='/app.js'></script>"
        "<script>const loaded = true;</script>"
        "<a href='/about'>About this public page</a>"
        "<p>This visible paragraph is long enough to appear in the page preview.</p>"
    )
    monkeypatch.setattr(
        website,
        "_fetch_public_page",
        lambda url: ("https://example.com/", 200, None, markup.encode()),
    )

    graph = website.inspect_website("https://example.com")

    assert graph["source"]["kind"] == "website"
    assert graph["page_facts"]["heading_count"] == 1
    assert graph["page_facts"]["script_reference_count"] == 1
    assert graph["page_facts"]["same_origin_link_count"] == 1
    assert len(graph["nodes"]) == 3
    assert graph["execution_observed"] is False
    assert "scripts were not executed" in graph["coverage"]
