# Vibesplain product specification

## Product promise

**You built it. Now understand it.**

Vibesplain helps developers see how a codebase fits together. A user adds a local or GitHub repository, Vibesplain builds a source-grounded knowledge graph, and a natural-language question produces a focused, interactive map that can be inspected back to source.

## Functional foundation

The current working slice imports public GitHub repositories by URL (pinned to a commit SHA) or inspects a single public website URL. Repository analysis produces bounded file nodes, syntax-derived declaration evidence, and candidate local-import edges; the React Flow workspace displays the returned graph and evidence. Users can ask an optional natural-language question: the API deterministically retrieves a bounded subset of matching nodes and adjacent edges, then OpenAI may explain only that evidence. Returned citations and focused graph IDs are validated against the retrieved records. A separate deterministic map-search mode remains available without an AI key.

Website inspection is a server-side fetch of one HTML page, not a browser observation session. JavaScript is not run, external script/asset references are not fetched, linked pages are not crawled, and backend behavior is not visible. Website answers are limited to that page evidence. GitHub repositories are public-only. Graphs are held in the browser session and are not persisted.

## Users and need

- Developers building with AI coding tools who want a reliable mental model of generated software.
- Engineers exploring an unfamiliar project, debugging a flow, assessing a change, or onboarding.
- Learners who want visual and evidence-based explanations of real code.

Users need to find which components matter, where data or control moves, what depends on a change, and which statements are supported by code. A chat response alone is difficult to verify and hard to navigate.

## Main product areas

1. **Repository workspace:** immutable versions, analysis coverage, language inventory, exclusions, and job progress.
2. **System map:** overview at repo/service/module levels, zoom, pan, search, filters, grouping, edge inspection, and node detail.
3. **Prompt-to-map:** natural-language question generates a bounded evidence-linked map and explanation.
4. **Source explorer:** open the relevant code range and inspect definitions, references, imports, calls, and confidence.
5. **Flow explorer:** follow statically derived paths step by step, with relation authority clearly labeled.
6. **Impact analysis:** display known dependents and dependencies from the selected symbol/file/service.
7. **Language coverage:** show per-language parser and semantic support tiers, not a misleading single “analyzed” badge.

## Interaction model

The graph is the primary navigation surface. Ask mode explains a question from retrieved graph evidence and highlights cited nodes; map-search mode deterministically focuses matching files and adjacent edges. Selecting nodes opens source evidence; filters can narrow by language, folder, entity type, edge authority, and confidence. The map remains useful without a model by providing search, browse, and deterministic relation views.

## Language strategy

Vibesplain is designed for many languages. Tree-sitter provides broad syntax parsing. Language-specific extractors and resolvers add structural and semantic depth. The product reports capability levels per language and repository: detected, parsed, structure extracted, symbols resolved, and framework-aware. A syntax tree alone never implies complete cross-file or runtime understanding.

Initial broad language registry should include common languages (Python, JS/TS, Java, Go, Rust, C/C++, C#, Ruby, PHP, Swift, Kotlin, Scala, Bash, PowerShell, SQL) and architecture-relevant markup/configuration/build files (HTML, CSS, JSON, YAML, TOML, XML, Dockerfile, Terraform/HCL and common manifests). Exact support is determined by installed, pinned parser bundles and extractor coverage.

## Product behavior and accuracy

- Store/index facts deterministically, tie them to immutable repository versions, and preserve evidence.
- Ask an LLM only after deterministic retrieval. The LLM may organize and explain candidate facts, not create graph facts.
- Validate all generated citations and IDs before display.
- Send only bounded, relevant graph records to the model; treat source text and prompts as untrusted input.
- Keep parser observations, resolver conclusions, framework rules, model suggestions, and future runtime observations distinguishable.
- Mark flow maps as static source-derived approximations unless a separately designed runtime facility observes execution.
- Show incomplete parsing, unresolved edges, exclusions, confidence, and limitations.

## Safety and privacy

Imported code is never executed or installed. User repositories and prompts are untrusted content. Apply file/size/time/memory limits, defend against unsafe archives and arbitrary URL fetching, exclude likely secrets, keep credentials server-side, and avoid logging source or prompts by default. Before AI use, explain that the question and matched evidence are sent to OpenAI and obtain explicit consent. The provided key is held in API-process memory under a one-hour session, is never persisted, and can be forgotten earlier; deterministic map search requires no key. Support deletion of source snapshots and derived records.

## Experience success measures

- Users can identify a main feature path and inspect the code behind each map element.
- Questions lead to smaller, more navigable maps than the full repository graph.
- Users can tell what is known, inferred, unresolved, or unsupported.
- Multi-language repositories show which portions received syntax-only versus deeper analysis.
- The no-LLM path supports repository search, graph browsing, impact traversal, and evidence inspection.
