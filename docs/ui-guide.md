# Vibesplain example UI guide

## Workspace concept

The map is the main work surface. The UI should feel like an engineering instrument: information-dense but calm, with direct access to evidence and clear uncertainty labels. The demo map is an illustrative multi-language commerce system; every sample count, node, code excerpt, and relation must be labeled as demo data until backed by the API.

## Main screen regions

- **Repository sidebar:** repo/version switcher; overview, flows, impact, and files navigation; language inventory and filters.
- **Top bar:** repository and immutable commit/version, analysis health, coverage entry point, search, settings.
- **Canvas:** interactive React Flow graph with grouped services/files, labeled edges, minimap, zoom, fit, and map-layout controls. Visible nodes fit the canvas on load and resize; manual pan and zoom remain available.
- **Flows view:** repository-specific route, function, and source-file nodes, with bounded code excerpts shown from the selected file and explicit file-contains-route/function links plus static handler, call, and candidate import relationships. The illustrative demo is intentionally replaced by a repository-connect prompt here; it must not look like real analysis.
- **Question composer:** asks natural-language questions, offers starter questions, and shows when the answer is based on demo/sample data.
- **Inspector panel:** selected node/edge name, language, file and lines, evidence excerpt, extraction method, confidence, incoming/outgoing relations, and expand/open actions.
- **Coverage view:** per-language tier, file counts, errors, exclusions, and unresolved links.

## Example demonstration graph

Show a fictional commerce request crossing TypeScript UI, a Python API gateway, Go identity service, Java order service, Kotlin payment component, SQL/PostgreSQL, a message broker, and a Rust notification worker. Add Terraform and YAML nodes for infrastructure/config context. These are explanatory sample relationships, not parsed facts. Mark each node “Demo” and each edge as “illustrative” until the data model is connected.

## Interaction examples

- Search “checkout” focuses matching symbols/services and related edges.
- Prompt “What happens after checkout?” generates a selected path and source references from available evidence.
- Select an edge to see its relation kind, authority, evidence range, and confidence.
- Select a node to inspect source lines and expand callers/dependencies.
- Filter to Kotlin or SQL and preserve the surrounding cross-language context as dimmed nodes or a small “outside filter” boundary.
- Click language coverage to see whether that language was only parsed or also semantically resolved.
- Clicking playback advances through a **static source-derived path**, never claiming runtime execution.

## UI states required

- Empty workspace and add-repository guidance.
- Snapshot loading and analysis stages.
- Complete, partial, unsupported-language, and failed analysis states.
- Graph with no prompt result, prompt generating, prompt result, and no grounded result.
- Parser-only vs semantic capability labeling.
- Model unavailable fallback and source-retention/model-sharing notice.
- Very large graph: request a bounded view rather than dumping all nodes.

## Design system direction

Use the current dark, graphite canvas with muted borders and restrained green accent. Assign color to semantic categories/languages with a legend; do not use color alone to convey confidence. Keep typography readable at map-scale. Maintain keyboard navigation, visible focus, reduced-motion support, and responsive behavior. Do not let sample statistics imply real analysis.
