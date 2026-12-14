# Vibesplain

**You built it. Now understand it.**

Vibesplain builds source-grounded maps of software systems so developers can explore how repositories fit together, trace source-derived paths, inspect evidence, and ask focused questions. The system is designed for mixed-language repositories and reports parser and semantic coverage separately.

## Current project state

- The React Flow workspace starts with a clearly labeled illustrative graph and can replace it with a map from a public GitHub repository or a public website page.
- GitHub repositories are pinned to a commit SHA, bounded to a small archive and file set, parsed without executing code, and mapped to parser-observed declarations plus candidate local import edges.
- The repository Flows view maps source files alongside route and function nodes, shows bounded excerpts of related source contents, and links files to contained routes/functions and candidate imports. It extracts static same-language call candidates across Python, JavaScript/TypeScript, Java, Go, Rust, C#, PHP, Swift, and Kotlin. Route-to-handler conventions cover Python decorators, Express-style JavaScript/TypeScript registrations, Spring Java/Kotlin annotations, and Go router/`HandleFunc` registrations; ambiguous calls and dynamic route prefixes remain unresolved.
- Website inspection fetches one HTML response and reports headings, inline text, script references, and same-origin links. It does not execute JavaScript, fetch linked assets/pages, or observe server-side behavior.
- The UI renders source-specific files, language counts, graph relationships, source excerpts, parser status, and relation provenance. Users can either ask an optional evidence-grounded question or use deterministic map search without a model key.
- FastAPI exposes health, language capabilities, bounded single-file parsing, uploaded-file analysis, GitHub analysis, website inspection, and evidence-grounded assistant endpoints.
- A curated registry covers common code, markup, data, and infrastructure languages. Docker image build provisions approved Tree-sitter grammars; runtime grammar lookup is cache-only.
- Analysis results currently live only in the browser session. Persistent repository/version storage, asynchronous workers, deeper call/framework resolution, and durable deletion controls remain future work.

## System direction

See [the architecture](docs/architecture.md), [product specification](docs/product-spec.md), [example workspace UI guide](docs/ui-guide.md), [language support model](docs/language-support.md), and [implementation plan](docs/implementation-plan.md). The architecture separates parsing from language-specific semantic resolution so broad language recognition does not overstate understanding.

## Run locally

Prerequisites: Docker Compose, internet access during image build for pinned packages and grammar bundles, and Node.js 22 only if running the web app outside Compose.

```sh
docker compose up --build
```

- Web: `http://localhost:5173`
- API health: `http://localhost:8000/health`
- Language capabilities: `http://localhost:8000/api/v1/languages`
- API docs: `http://localhost:8000/docs`
- The Compose PostgreSQL port binds to localhost only; its fallback credentials are for local development and must not be used in a network-accessible deployment.

To run the API directly from the repository root:

```sh
cd apps/api
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m vibesplain.languages.install
uvicorn vibesplain.main:app --reload --port 8000
```

In another terminal, run the web client with `cd apps/web && npm install && npm run dev`. Its default proxy target is `http://localhost:8000`.

## Deploy on Render

Create a Render Blueprint from this repository and deploy `render.yaml`. It provisions the API and static web app, configures the API health check and cross-origin access, and connects the web app to the API. The API uses Render's assigned port. The free API service may take a short time to wake after inactivity.

## Accuracy and safety boundaries

- Imported repository code is data. The analyzer never executes it, installs dependencies, or invokes scripts.
- Tree-sitter parsing recognizes syntax; semantic relationships require language-aware extractors and resolvers.
- Vibesplain reports parser availability and semantic capability separately.
- Static paths are source-derived approximations, never observed runtime traces.
- GitHub import currently supports public repositories only. Website inspection is a server-side single-page HTML fetch, not a browser session or full site crawl.
- Grammar bundles are provisioned from a code-owned allowlist at build time; file names do not trigger downloads during analysis.
- AI answers are optional and require a user-provided OpenAI API key plus explicit consent. Only the question and a bounded set of matched graph evidence are sent to OpenAI; model citations and map IDs are checked against the retrieved graph before display.
- The API keeps an OpenAI key in process memory under a one-hour session, never in browser storage or a database. Expired entries are swept from memory; the user can explicitly forget the key earlier. Search and map browsing do not require it.
- Source excerpts are held in the returned in-memory graph; they are not persisted by the current API. OpenAI handles the context under its own service terms, so users should not submit sensitive source without authorization.

## Project layout

```text
apps/web/                 React + TypeScript workspace
apps/api/vibesplain/      FastAPI, language registry, static parser
fixtures/                 Multi-language demo repositories
docs/                     Product, architecture, UI, decisions
```
