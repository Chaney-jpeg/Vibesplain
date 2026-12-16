# Session handoff — variable data-flow view and production hardening

## What was verified (commands actually run)
- Baseline before changes: `pytest` 37 passed; `npm run build` passed.
- After changes: `ruff check vibesplain tests` clean; `pytest -q` 69 passed; `npm test` (Vitest) 6 passed; `npm run build` passed.
- Visual check: Variables view rendered 14 nodes / 13 edges from a sample response with no console errors; System map view unaffected (Playwright, API response mocked).

## What changed
- New: `analysis/variables.py`, `analysis/variable_graph.py`, API fields `variable_nodes/edges/coverage/evidence_truncated/bindings_total`, `variables` capability per language, Variables view + inspector relations in the UI, `analysisGraph.ts` (types + response guard extracted from `App.tsx`).
- Fixed: Python relative imports (`from .x import y`) never resolved, so those import edges were missing.
- Hardening: `intake_exclusions` reporting, credential-filename filter, 60 s analysis budget, `MAX_CONCURRENT_ANALYSES` (429), optional `GITHUB_TOKEN`, `OPENAI_MODEL`, malformed GitHub JSON -> 422 instead of 500, non-root Docker user + HEALTHCHECK, corrected `.env.example`, CI workflow, README/CLAUDE.md/language docs.

## Not verified / known gaps
- Dockerfile changes were not built (no Docker daemon in the authoring environment). CI workflow has not run on GitHub.
- Not tested against a live GitHub repository from the authoring environment (network allowlist); GitHub intake is covered by mocked-archive tests.
- Upload endpoint still rejects the whole request for a hidden/ignored path (GitHub intake skips and counts it). Decide which behavior is wanted.
- Assistant does not yet receive variable nodes as evidence. Map search does include them.
- PostgreSQL is provisioned by Compose but unused; assistant sessions are per-process memory; no rate limiting by client (only a global concurrency cap).
- `App.tsx` remains a large single component; only the types/guard were split out.
