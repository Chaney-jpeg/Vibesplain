import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator
from starlette.responses import JSONResponse

from vibesplain.analysis import assistant
from vibesplain.analysis.assistant import AssistantProviderError
from vibesplain.analysis.parser import (
    ParserUnavailableError,
    UnsupportedLanguageError,
    language_capabilities,
    parse_source,
)
from vibesplain.analysis.repository import analyze_files, analyze_github_repository
from vibesplain.analysis.website import inspect_website

app = FastAPI(
    title="Vibesplain API",
    description="Evidence-backed codebase understanding and visualization.",
    version="0.1.0",
)

MAX_CONCURRENT_ANALYSES = max(1, int(os.environ.get("MAX_CONCURRENT_ANALYSES", "4") or "4"))
_analysis_slots = threading.BoundedSemaphore(MAX_CONCURRENT_ANALYSES)


@contextmanager
def analysis_slot() -> Iterator[None]:
    """Bound concurrent CPU-heavy analyses per process; excess requests get HTTP 429."""
    if not _analysis_slots.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="The analysis service is busy. Try again in a moment.")
    try:
        yield
    finally:
        _analysis_slots.release()


frontend_host = os.environ.get("FRONTEND_HOST", "").strip()
if frontend_host:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[f"https://{frontend_host}"],
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type", "x-openai-api-key", "x-vibesplain-session-token"],
    )


@app.get("/", tags=["operations"])
def root() -> dict[str, str]:
    """Point API visitors to health, docs, and the web workspace."""
    return {
        "service": "Vibesplain API",
        "status": "ok",
        "health": "/health",
        "docs": "/docs",
        "languages": "/api/v1/languages",
    }


@app.get("/health", tags=["operations"])
def health() -> dict[str, str]:
    """Return a lightweight process health response."""
    return {"status": "ok", "service": "vibesplain-api"}


class ParseFileRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    content: str = Field(max_length=1_000_000)


class RepositoryFile(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    content: str = Field(max_length=1_000_000)


class AnalyzeFilesRequest(BaseModel):
    files: list[RepositoryFile] = Field(min_length=1, max_length=250)
    label: str = Field(default="Uploaded files", min_length=1, max_length=200)


class AnalyzeGitHubRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class InspectWebsiteRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)


class AssistantConsentRequest(BaseModel):
    share_evidence_with_openai: bool


class AssistantSymbol(BaseModel):
    kind: str = Field(default="", max_length=80)
    name: str = Field(default="", max_length=200)
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    excerpt: str = Field(default="", max_length=400)


class AssistantNodeData(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    path: str = Field(min_length=1, max_length=2048)
    language: str = Field(default="", max_length=100)
    snippet: str = Field(default="", max_length=2000)
    confidence: str = Field(default="", max_length=300)
    source_start_line: int | None = Field(default=None, ge=1)
    source_end_line: int | None = Field(default=None, ge=1)
    symbols: list[AssistantSymbol] = Field(default_factory=list, max_length=100)


class AssistantNode(BaseModel):
    id: str = Field(min_length=1, max_length=256)
    data: AssistantNodeData


class AssistantEdgeData(BaseModel):
    authority: str = Field(default="", max_length=300)
    source_path: str = Field(default="", max_length=2048)
    start_line: int | None = Field(default=None, ge=1)
    excerpt: str = Field(default="", max_length=500)


class AssistantEdge(BaseModel):
    id: str = Field(min_length=1, max_length=512)
    source: str = Field(min_length=1, max_length=256)
    target: str = Field(min_length=1, max_length=256)
    label: str = Field(default="", max_length=300)
    data: AssistantEdgeData | None = None


class AskAssistantRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    source_kind: str = Field(pattern="^(github|website)$")
    source_label: str = Field(min_length=1, max_length=300)
    nodes: list[AssistantNode] = Field(min_length=1, max_length=250)
    edges: list[AssistantEdge] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def validate_graph_references(self) -> "AskAssistantRequest":
        node_ids = [node.id for node in self.nodes]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("Graph node IDs must be unique.")
        known_ids = set(node_ids)
        if any(edge.source not in known_ids or edge.target not in known_ids for edge in self.edges):
            raise ValueError("Every graph edge must reference nodes in this graph.")
        return self


@app.get("/api/v1/languages", tags=["analysis"])
def list_languages() -> dict[str, object]:
    """List registered languages and the grammar capabilities installed here."""
    languages = language_capabilities()
    return {
        "languages": languages,
        "registered_count": len(languages),
        "parser_ready_count": sum(bool(language["parser_available"]) for language in languages),
        "capability_note": "Parser availability is distinct from semantic resolution depth.",
    }


@app.post("/api/v1/analysis/parse-file", tags=["analysis"])
def analyze_file(request: ParseFileRequest) -> dict[str, object]:
    """Parse one bounded source file; this route never executes the input."""
    try:
        return parse_source(request.path, request.content).to_dict()
    except UnsupportedLanguageError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except ParserUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/analysis/files", tags=["analysis"])
def analyze_uploaded_files(request: AnalyzeFilesRequest) -> dict[str, object]:
    """Analyze selected text files without executing or installing repository code."""
    try:
        with analysis_slot():
            return analyze_files(
                [(item.path, item.content) for item in request.files],
                source_kind="upload",
                source_label=request.label,
            )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/analysis/github", tags=["analysis"])
def analyze_github(request: AnalyzeGitHubRequest) -> dict[str, object]:
    """Import a public GitHub repository at a pinned commit and analyze source files."""
    try:
        with analysis_slot():
            return analyze_github_repository(request.url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/analysis/website", tags=["analysis"])
def inspect_public_website(request: InspectWebsiteRequest) -> dict[str, object]:
    """Inspect one public HTML page; this does not discover backend source or execute JS."""
    try:
        return inspect_website(request.url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/assistant/session", tags=["assistant"])
def create_assistant_session(
    request: AssistantConsentRequest,
    api_key: str = Header(alias="x-openai-api-key", min_length=20, max_length=256),
) -> JSONResponse:
    """Keep a user-provided OpenAI key in bounded API-process memory only."""
    if not request.share_evidence_with_openai:
        raise HTTPException(status_code=400, detail="Confirm evidence sharing before enabling AI answers.")
    try:
        token, expires_in = assistant.create_api_session(api_key)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return JSONResponse(
        {"session_token": token, "expires_in": expires_in},
        headers={"Cache-Control": "no-store"},
    )


@app.delete("/api/v1/assistant/session", status_code=204, tags=["assistant"])
def delete_assistant_session(
    session_token: str = Header(alias="x-vibesplain-session-token", min_length=20, max_length=128),
) -> Response:
    """Forget a user-provided API key before its in-memory session expires."""
    assistant.delete_api_session(session_token)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@app.post("/api/v1/assistant/ask", tags=["assistant"])
def ask_assistant(
    request: AskAssistantRequest,
    session_token: str = Header(alias="x-vibesplain-session-token", min_length=20, max_length=128),
) -> JSONResponse:
    """Retrieve bounded graph evidence and ask OpenAI to explain only those facts."""
    api_key = assistant.get_api_key(session_token)
    if api_key is None:
        raise HTTPException(status_code=401, detail="AI session expired. Enter your OpenAI key again.")

    nodes = [node.model_dump() for node in request.nodes]
    edges = [edge.model_dump() for edge in request.edges]
    try:
        result = assistant.answer_question(
            request.question,
            request.source_kind,
            request.source_label,
            nodes,
            edges,
            api_key,
        )
    except AssistantProviderError as exc:
        if exc.status_code == 401:
            assistant.delete_api_session(session_token)
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return JSONResponse(result, headers={"Cache-Control": "no-store"})
