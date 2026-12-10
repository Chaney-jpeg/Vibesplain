# Vibesplain implementation plan

This is the first six-week product build sequence, not a reduced MVP. The weeks are milestones for a usable foundation; production depth across every language and framework will continue beyond them. Each phase keeps evidence provenance, mixed-language support, and non-execution of repository code as architectural constraints.

## Week 1 — Workspace and contracts

- Replace the illustrative-only workspace data model with versioned API contracts for repositories, snapshots, files, entities, relationships, evidence, and capability reports.
- Build an empty workspace, repository selector, analysis progress states, and coverage view alongside the example map.
- Establish API and web configuration, local development commands, dependency locking, and CI checks.
- Keep the example commerce map as a clearly labeled demo fixture.

## Week 2 — Repository snapshots and policy

- Add the local Vibesplain CLI to select a directory explicitly and create an immutable content manifest.
- Add GitHub public-repository intake pinned to commit SHA; design private access separately around OAuth and repository permissions.
- Apply ignore rules, generated/vendor detection, file-count and byte limits, binary detection, path validation, and likely-secret exclusion.
- Persist snapshot metadata and per-file intake decisions so skipped files are visible.

## Week 3 — Multi-language analysis pipeline

- Turn language detection and parser setup into versioned adapters with build-provisioned grammars.
- Run syntax parsing as bounded, replaceable worker tasks and persist partial results and failures per file.
- Add language-family structural extractors for definitions, imports, exports, and calls, with source byte/line evidence.
- Report capability tiers per file and language; preserve unresolved and ambiguous facts rather than guessing.
- Add parser fixtures for every registered grammar and record upstream package and grammar versions.

## Week 4 — Graph, storage, and deterministic exploration

- Add PostgreSQL migrations and repositories for snapshots, analysis jobs, graph entities, relationships, and evidence.
- Define stable graph IDs and provenance fields in the API contracts.
- Implement bounded graph queries, file/symbol search, dependency traversal, and impact analysis without requiring an LLM.
- Connect the React Flow canvas and inspector to real graph and evidence endpoints.
- Add graph pagination, filtering, grouping, and large-repository behavior.

## Week 5 — Source-derived flows and language resolvers

- Add import resolution and call candidates by language adapter, starting with popular ecosystems while preserving broad syntax coverage.
- Add project resolvers for manifests and module aliases without installing dependencies.
- Build static flow exploration and playback; label candidate, resolver-confirmed, and framework-derived relations distinctly.
- Add framework adapters for routes, dependency injection, event handlers, and schema bindings incrementally.

## Week 6 — Grounded questions and product hardening

- Add a provider-neutral model adapter and retrieval pipeline over bounded graph neighborhoods and source excerpts.
- Require structured responses that can only select retrieved entity/edge IDs and cite validated evidence ranges.
- Connect prompt-to-map, answer explanations, no-grounded-result behavior, and provider-unavailable fallback to the workspace.
- Add privacy controls for source retention and model sharing, deletion flows, audit metadata, and operational visibility.
- Threat-model and design any future runtime execution separately; keep it outside static analysis workers.

## Ongoing quality gates

- No imported code, package hooks, or repository scripts execute during ingestion or static analysis.
- Every shown relation has an authority label and reproducible evidence or is explicitly marked as a model suggestion/demo.
- A parser-only language is never presented as semantically resolved.
- Each phase includes unit, integration, and UI coverage before it is considered complete.
