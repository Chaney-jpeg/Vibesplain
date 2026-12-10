"""Limited, non-executing inspection of public website markup."""

from __future__ import annotations

import ipaddress
import socket
from collections import Counter
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse, urlunparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_PAGE_BYTES = 2_000_000
MAX_REFERENCES = 40


class _PageMarkup(HTMLParser):
    def __init__(self, origin: str) -> None:
        super().__init__(convert_charrefs=True)
        self.origin = origin
        self.scripts: list[str] = []
        self.routes: list[str] = []
        self.headings: list[str] = []
        self.text_fragments: list[str] = []
        self.tag_counts: Counter[str] = Counter()
        self._heading_depth = 0
        self._script_depth = 0
        self.inline_script_bytes = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tag_counts[tag] += 1
        values = dict(attrs)
        if tag == "script":
            self._script_depth += 1
            src = values.get("src")
            if src:
                resolved = urljoin(self.origin, src)
                if urlparse(resolved).scheme in {"http", "https"}:
                    self.scripts.append(resolved)
        if tag == "a":
            href = values.get("href")
            if href:
                resolved = urljoin(self.origin, href)
                parsed = urlparse(resolved)
                base = urlparse(self.origin)
                if parsed.scheme in {"http", "https"} and parsed.netloc == base.netloc:
                    route = urlunparse((parsed.scheme, parsed.netloc, parsed.path or "/", "", "", ""))
                    if route != self.origin and route not in self.routes:
                        self.routes.append(route)
        if tag in {"h1", "h2", "h3"}:
            self._heading_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"h1", "h2", "h3"} and self._heading_depth:
            self._heading_depth -= 1
        if tag == "script" and self._script_depth:
            self._script_depth -= 1

    def handle_data(self, data: str) -> None:
        value = " ".join(data.split())
        if not value:
            return
        if self._heading_depth and len(self.headings) < 20:
            self.headings.append(value[:180])
        elif self._script_depth:
            self.inline_script_bytes += len(data.encode("utf-8"))
        elif len(self.text_fragments) < 8 and len(value) > 24:
            self.text_fragments.append(value[:220])


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


def _validate_public_http_url(url: str) -> tuple[str, str]:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Enter a public http:// or https:// website URL without credentials")
    host = parsed.hostname.rstrip(".").lower()
    expected_port = 443 if parsed.scheme == "https" else 80
    if parsed.port is not None and parsed.port != expected_port:
        raise ValueError("Only websites on standard HTTP or HTTPS ports can be inspected")
    if host == "localhost" or host.endswith((".localhost", ".local")):
        raise ValueError("Local and private network websites cannot be inspected")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, expected_port, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise ValueError("The website hostname could not be resolved") from exc
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError("Only publicly reachable websites can be inspected")
    normalized = urlunparse((parsed.scheme, parsed.netloc, parsed.path or "/", "", parsed.query, ""))
    return normalized, host


def inspect_website(url: str) -> dict[str, object]:
    current, _ = _validate_public_http_url(url)
    opener = build_opener(_NoRedirect())
    payload = b""
    for _ in range(4):
        current, _ = _validate_public_http_url(current)
        request = Request(current, headers={"User-Agent": "Vibesplain-Page-Inspector/0.1", "Accept": "text/html"})
        try:
            with opener.open(request, timeout=8) as response:
                content_type = response.headers.get_content_type()
                if content_type not in {"text/html", "application/xhtml+xml"}:
                    raise ValueError("The URL did not return an HTML page")
                payload = response.read(MAX_PAGE_BYTES + 1)
                if len(payload) > MAX_PAGE_BYTES:
                    raise ValueError("The page exceeds the 2 MB inspection limit")
                break
        except HTTPError as exc:
            if exc.code in {301, 302, 303, 307, 308}:
                location = exc.headers.get("Location")
                if not location:
                    raise ValueError("The website returned a redirect without a destination") from exc
                current = urljoin(current, location)
                continue
            raise ValueError(f"Website returned HTTP {exc.code}") from exc
        except URLError as exc:
            raise ValueError("Could not fetch this public website") from exc
    else:
        raise ValueError("The website redirected too many times")

    page_url, _ = _validate_public_http_url(current)
    page = _PageMarkup(page_url)
    try:
        page.feed(payload.decode("utf-8", errors="replace"))
    except Exception as exc:
        raise ValueError("The page markup could not be parsed") from exc

    title = page_url
    page_id = "page:" + page_url
    nodes: list[dict[str, object]] = [{
        "id": page_id,
        "type": "service",
        "position": {"x": 40, "y": 160},
        "data": {
            "title": urlparse(page_url).netloc,
            "type": "Public website page",
            "language": "HTML",
            "path": page_url,
            "lines": str(len(payload.splitlines())),
            "snippet": "\n".join(page.text_fragments)[:700] or "Page fetched; no readable text was extracted.",
            "tone": "blue",
            "confidence": "Observed in fetched page markup",
            "headings": page.headings,
        },
    }]
    edges: list[dict[str, object]] = []
    unique_scripts = list(dict.fromkeys(page.scripts))[:MAX_REFERENCES]
    unique_routes = list(dict.fromkeys(page.routes))[:MAX_REFERENCES]
    references = [(value, "script", "loads script") for value in unique_scripts]
    references.extend((value, "route", "links to") for value in unique_routes)
    for index, (target, kind, label) in enumerate(references):
        node_id = f"{kind}:{target}"
        nodes.append({
            "id": node_id,
            "type": "service",
            "position": {"x": 390 + (index // 8) * 250, "y": 30 + (index % 8) * 115},
            "data": {
                "title": urlparse(target).path.rsplit("/", 1)[-1] or urlparse(target).netloc,
                "type": "Script reference" if kind == "script" else "Linked page",
                "language": "JavaScript" if kind == "script" else "HTML",
                "path": target,
                "lines": "—",
                "snippet": f"Discovered as a {kind} reference in the fetched page markup.",
                "tone": "yellow" if kind == "script" else "cyan",
                "confidence": "Page markup reference; target not fetched",
            },
        })
        edges.append({
            "id": f"page-ref:{index}",
            "source": page_id,
            "target": node_id,
            "label": label,
            "markerEnd": {"type": "arrowclosed"},
            "data": {"authority": "Observed in fetched page markup", "source_path": page_url, "start_line": None},
        })
    return {
        "source": {"kind": "website", "label": title, "revision": None},
        "snapshot_id": None,
        "nodes": nodes,
        "edges": edges,
        "files_analyzed": 1,
        "files_with_parser_gaps": 0,
        "unsupported_files_excluded": 0,
        "language_counts": {"HTML": 1, **({"JavaScript": len(unique_scripts)} if unique_scripts else {})},
        "coverage": "One public HTML response was fetched. Script references and same-origin links are page-markup observations only; scripts were not executed or fetched, and backend code is not visible.",
        "execution_observed": False,
        "page_facts": {"heading_count": len(page.headings), "script_reference_count": len(unique_scripts), "same_origin_link_count": len(unique_routes), "inline_script_bytes": page.inline_script_bytes},
    }
