# Vibesplain system architecture

## Product direction

Vibesplain is a source-grounded codebase intelligence workspace. It should accept real repositories, understand their structure across languages, and let people explore how components relate through maps, evidence, natural-language questions, and source-derived flows.

Language breadth is a product requirement. The system must separate **syntax parsing coverage** from **semantic understanding depth**: a grammar can recognize source structure without being able to resolve the exact target of every import or call. Show language and feature coverage explicitly rather than implying equal support everywhere.

## System overview

```mermaid
flowchart LR
  U[Developer] --> WEB[React + TypeScript workspace]
  WEB --> API[FastAPI application]
  CLI[Local Vibesplain CLI] --> API
  GH[GitHub provider] --> ING[Repository intake]
  API --> JOBS[(PostgreSQL jobs)]
  ING --> SNAP[Immutable repository snapshot]
  JOBS --> WORKER[Analysis workers]
  SNAP --> WORKER
  WORKER --> FILTER[File policy and language detection]
  FILTER --> PARSE[Tree-sitter parser registry]
  PARSE --> EXTRACT[Language-aware extractors]
  EXTRACT --> NORMALIZE[Versioned Vibesplain graph]
  NORMALIZE --> DB[(PostgreSQL graph + evidence)]
  API --> RETRIEVE[Graph search and bounded retrieval]
  DB --> RETRIEVE
  RETRIEVE --> MODEL[LLM adapter]
  MODEL --> VALIDATE[Validate IDs and citations]
  VALIDATE --> API
  API --> WEB
  WEB --> FLOW[React Flow workspace]
```

Build as a modular monolith with a separate worker process from the same Python package. Use PostgreSQL for durable state. Keep parser, semantic extractor, graph, and model-provider boundaries behind interfaces so expensive components can be separated only when usage requires it.

## Main components

### Web workspace

React, TypeScript, Vite, and React Flow. The workspace contains repository/version selection, interactive graph canvas, file/symbol explorer, language and confidence filters, a source inspector, question composer, flow playback, and impact views. Map nodes and edges must preserve stable IDs that resolve back to API evidence.

### API

FastAPI handles repository/version lifecycle, analysis jobs, graph queries, source evidence, map sessions, provider calls, and capability reporting. Keep routes thin and validate all inputs. Serve OpenAPI contracts for a generated or contract-checked TypeScript client.

### Repository intake

- **GitHub:** provider adapter resolves branch or tag to an immutable commit SHA, then downloads only from allowlisted GitHub hosts. Public repositories first; private repositories require an explicit OAuth and access-control design.
- **Local:** CLI lets the user choose a directory, applies local ignore rules, builds a bounded manifest, and uploads a versioned snapshot. The server never scans arbitrary host paths.
- Normalize both paths into the same snapshot interface. Snapshot IDs must not mutate when a branch moves.

### Analysis coordinator and workers

The coordinator creates jobs and records progress. Workers claim jobs with leases, analyze files independently, persist partial results, and report file-level errors. Begin with a PostgreSQL-backed job table; keep an interface for a later external queue. Workers must be replaceable and idempotent for a given snapshot and analyzer version.

## Multi-language analysis design

### Layer 1: file detection and grammar parsing

Use a curated, versioned language registry that maps extensions and special filenames to canonical Tree-sitter grammar IDs. Tree-sitter provides concrete syntax trees across a broad parser ecosystem; its official catalog includes hundreds of grammars, but parser availability, maintenance, and grammar quality differ. Pin and package approved grammars at build time. Never let an untrusted repository filename trigger an arbitrary grammar download at runtime.

The first registry should cover common source languages and ecosystem files: Python, JavaScript, TypeScript/TSX, Java, Go, Rust, C/C++, C#, Ruby, PHP, Swift, Kotlin, Scala, Bash/PowerShell, SQL, HTML/CSS, JSON/YAML/TOML/XML, Dockerfile, Terraform/HCL, and common build/manifest formats. Extend the registry by adding a parser package, extension tests, and a compatibility record.

### Layer 2: shared structural extraction

Create common records for files, modules, packages, classes/types, functions/methods, symbols, imports, exports, calls, and source evidence. Extract basic syntax structures where a parser is available. Preserve raw qualified names and unresolved import/call expressions instead of guessing.

### Layer 3: language-family and language-specific semantics

Use extractor adapters for symbol rules, name resolution, module paths, scopes, overloads, macros, and framework conventions. The current bounded flow pass extracts same-language call-name candidates for Python, JavaScript/TypeScript, Java, Go, Rust, C#, PHP, Swift, and Kotlin. Initial route-to-handler conventions cover Python decorators, Express-style JavaScript/TypeScript registrations, Spring annotations, and Go router/`HandleFunc` calls. A language can advance through capability tiers independently:

1. **Recognized:** extension/name detection.
2. **Parsed:** syntax tree and parse errors.
3. **Structure:** definitions, imports, and exports extracted with evidence.
4. **Resolved:** cross-file symbol/import/call targets resolved in the repository context.
5. **Framework-aware:** routes, dependency injection, schema bindings, event handlers, or framework-specific flows.

Expose the tier per language and per repository version. New languages should begin at the highest reliably supported tier, not inherit unsupported capabilities from another language adapter.

### Layer 4: project and ecosystem resolvers

Resolve imports using repository metadata and lockfiles/manifests without installing dependencies. Resolver plugins understand project conventions such as Python package layouts, TS path aliases, Go modules, Cargo, Maven/Gradle, .NET projects, Ruby gems, PHP Composer, SwiftPM, and Kotlin/Scala builds. Unavailable external packages remain external or unresolved nodes.

## Evidence graph and storage

PostgreSQL is the source of truth. Use relational tables and foreign keys for immutable repository versions, files, entities, relationships, evidence, analysis jobs, and map sessions. JSONB is suitable for bounded language-specific metadata; core identity and provenance stay typed columns. Use NetworkX or a bounded adjacency structure in memory for traversals. Add a separate graph database only after production query patterns justify it.

Every graph fact should carry:

- immutable repository-version ID and analyzer/extractor version;
- entity or edge kind and stable identity;
- source file and byte/line range when the source supports it;
- extraction method (parser-observed, resolver-derived, framework rule, or model suggestion);
- confidence and resolution status;
- limitations or unresolved alternatives where relevant.

Store source files as content-addressed objects or bounded database records behind a `SourceStore` interface. For local development, filesystem storage is sufficient. Production should use encrypted object storage with explicit retention and deletion. Keep metadata/evidence separate from source bytes so source can be deleted without losing the analysis provenance record.

## Analysis pipeline

1. Pin a Git commit or local upload snapshot and record its content manifest.
2. Apply file count, size, ignore, generated/vendor, binary, and likely-secret policies. Persist exclusions and coverage.
3. Detect language from curated extension and special-file rules; report ambiguous and unsupported files.
4. Parse supported source files with preinstalled, versioned grammars. Treat source as adversarial parser input; enforce byte, time, memory, and concurrency limits.
5. Run structural extractors and resolvers as independent passes. A failed pass must not erase successful facts from other files or languages.
6. Normalize and persist versioned graph facts with evidence and confidence.
7. Build deterministic overview/search/impact queries from graph data.
8. For natural-language questions, retrieve a bounded subgraph and minimum necessary excerpts first.
9. Ask an LLM for selection, ordering/grouping, and explanation in a strict schema. Do not allow it to create node/edge IDs or source claims.
10. Validate every generated reference against retrieved records, then return graph payload, explanation, coverage, and limitations.

## AI layer

LLMs are optional interpreters of evidence, never the index or system of record. Keep a provider adapter, prompt/schema versions, token/context budgets, and deterministic fallback. Model output is untrusted. Validate IDs, edge direction, cited file/line ranges, and claims against the retrieved graph. Keep model/provider, prompt version, and request metadata auditable without logging source text or secrets. Tell users which excerpts leave their environment.

## Flow and execution language

MVP and early product flows are **static source-derived traces/simulations**. They are not observations of program execution. Current call edges require a unique same-language function-name candidate (preferring one in the same file); route edges cite a recognized registration convention and its handler declaration. Unresolved names, dynamic dispatch, router mounts, and generated behavior remain unknown. Keep static call candidates, resolver-confirmed calls, model-suggested edges, and future runtime observations as separate edge authorities. Do not merge them into one unlabeled confidence score. Any later dynamic tracing or sandbox execution requires a separate threat model and architecture review.

## Core API surface

- `POST /api/repositories` — create/import repository.
- `POST /api/repositories/{id}/versions` — pin a Git revision or upload snapshot.
- `POST /api/versions/{id}/analysis-jobs` — enqueue analysis.
- `GET /api/analysis-jobs/{id}` — status, stage, progress, and partial failures.
- `GET /api/versions/{id}/capabilities` — languages, parser/extractor/resolution tiers, exclusions, and coverage.
- `GET /api/v1/languages` — installed parser readiness by registered language.
- `POST /api/v1/analysis/parse-file` — bounded syntax-only file parse for local exploration.
- `GET /api/versions/{id}/graph` — filtered/bounded overview graph.
- `POST /api/versions/{id}/maps` — natural-language question to evidence-backed map.
- `GET /api/entities/{id}` — details, adjacent edges, and source excerpt.
- `GET /api/entities/{id}/impact` — evidence-backed dependent/dependency results.
- `GET /api/versions/{id}/files/{file_id}/source` — permission-checked bounded source excerpt.

## Security, privacy, and reliability

- Never execute imported code, scripts, tests, package hooks, or dependency installers.
- Treat repositories, comments, prompts, and model outputs as hostile data.
- Validate GitHub URLs and redirects; do not accept arbitrary fetch URLs.
- Reject archive traversal, unsafe symlinks, decompression bombs, excessive file counts/sizes, and invalid encodings safely.
- Build parser bundles from a pinned allowlist; analysis workers should not download grammars at runtime.
- Run parsers with bounded resources and isolate high-risk parsing workloads as the system hardens.
- Exclude or redact secrets and avoid source/prompt content in logs.
- Make source/model data handling visible; implement deletion for source and derived data.
- Maintain file-level parse errors and partial success rather than failing a whole repository.

## Repository layout

```text
apps/web/                         React workspace
apps/api/vibesplain/
  api/                             FastAPI routers and schemas
  repositories/                    GitHub/local snapshot intake
  analysis/                         job orchestration and pipeline
  languages/                       language registry and parser setup
  extractors/                       shared + language-specific semantics
  graph/                            normalization, query, impact
  evidence/                         provenance and source store
  ai/                               retrieval, provider adapters, validation
  db/                               models and migrations
packages/contracts/                 API types
packages/cli/                       explicit local repository selector/uploader
fixtures/                            multi-language demo applications
docs/                                product, architecture, UI, decisions
```

## Build decisions

- Start with a broad parser registry plus deeper semantic adapters for selected popular languages; this satisfies broad recognition without claiming equal semantic depth.
- Ship parser grammars in the worker image from a versioned allowlist. Do not download a grammar because of a user-provided file.
- Keep the graph relational first; evaluate query behavior before adopting specialized graph storage.
- Use immutable snapshots and versioned analysis output so every answer can be reproduced and compared.
- Keep source bytes in a separately deletable store; keep provenance as durable metadata.
