# Language support model

Vibesplain's language support is a capability profile, not a yes/no badge. Each repository version records what the available tooling actually did.

## Capability levels

| Level | Meaning | Examples of evidence |
|---|---|---|
| Detected | A repository file was associated with a registered language | Filename rule and content-type decision |
| Parsed | The approved grammar produced a syntax tree | Parser and grammar version; syntax error count |
| Structured | Definitions/import expressions were extracted | Entity kind/name/path/line ranges and extractor version |
| Resolved | Cross-file symbols and imports resolve in the repository snapshot | Resolver rule, candidates, chosen target, unresolved alternatives |
| Framework-aware | Framework-specific routes/handlers/injection/events were recognized | Rule/plugin identity and source evidence |

Do not imply a higher level from a lower one. Tree-sitter provides broad grammar coverage, but a parsed tree does not by itself resolve runtime dispatch, reflection, dependency injection, generated code, or package behavior.

## Initial grammar registry

Current registry in `apps/api/vibesplain/languages/catalog.py` includes these code and system languages: Python, JavaScript, TypeScript/TSX, Java, Go, Rust, C, C++, C#, Ruby, PHP, Swift, Kotlin, Scala, Bash, PowerShell, Elixir, Erlang, Clojure, Haskell, Lua, R, Dart, Objective-C, OCaml, Perl, and Fortran.

It also includes architecture and data formats: SQL, HTML, CSS/SCSS, Vue, Svelte, JSON, YAML, TOML, XML, HCL/Terraform, Dockerfile, Make, and Markdown.

This 42-entry registry expresses intended parser acquisition and extension mapping. Actual parser readiness is reported by `/api/v1/languages` and depends on the build-provisioned grammar bundle. A language entry does not imply import/call resolution is implemented. Tree-sitter Language Pack has a broader ecosystem; Vibesplain deliberately chooses and provisions a reviewed subset instead of downloading parsers based on repository input.

The current single-file parser caps input at 1 MB, applies a 5-second parse timeout and stops its evidence walk after 200,000 syntax nodes. It reports definitions and import expressions only when generic grammar node patterns match; the result is not a complete symbol index.

## Static flow extraction

The repository graph has a separate Flows view. It creates source-backed route and function/method nodes, adds contextual file nodes with bounded excerpts of the related route/function contents, and links files to those contents and candidate imports; it never executes imported code. The source-file nodes are contextual copies for this view, so they do not replace the overview map's file nodes.

| Languages | Call syntax patterns | Route-to-handler conventions |
|---|---|---|
| Python | `call` expressions | FastAPI/Flask-style `@router.get/post/...` and `route` decorators |
| JavaScript, TypeScript, TSX | `call_expression` | Express-style `app`/`router` HTTP verb calls with a named handler |
| Java, Kotlin | `method_invocation` / `call_expression` | Spring `@GetMapping`, `@PostMapping`, `@PutMapping`, `@PatchMapping`, `@DeleteMapping`, and `@RequestMapping` annotations |
| Go | `call_expression` | Gin-style router verb calls and `net/http` `HandleFunc` registrations |
| Rust, C#, PHP, Swift | Registered call-expression patterns | Not yet framework-aware |

Call edges are emitted only when a call's final name uniquely matches an extracted function or method in the same language. A same-file match takes precedence; otherwise, only one repository-wide match is accepted. This is a conservative name-based candidate, not proof of dispatch: receiver types, overloads, imports, aliases, dynamic calls, macros, and external packages are not resolved. Ambiguous or unmatched calls are omitted rather than guessed.

Route nodes preserve literal route text and decorator/annotation/registration evidence. Handler links are marked with the framework convention that produced them. Router mounts, class-level prefixes, generated routes, dynamic paths, and callback expressions that are not named symbols are not resolved. In particular, an empty route path stays empty and is labeled as having an unresolved effective path; it is not silently rewritten to `/`.

The API reports per-language call-pattern and route-convention capability at `/api/v1/languages`. Repository responses report flow coverage and whether evidence limits truncated extraction. Static flows are approximations, never runtime traces.

## Variable data-flow extraction

The Variables view is built by `analysis/variables.py` (per-file evidence) and `analysis/variable_graph.py` (cross-file linking). Supported: Python, JavaScript, TypeScript, TSX (`variables` in `/api/v1/languages`; other languages report `not implemented`).

Per file it records bindings (assignments, destructuring, augmented assignments, `for` targets, JS declarators, parameters), the names and callees each binding reads, call arguments (positional and Python keyword), and returned names, including arrow-function expression bodies. Linking rules:

| Relation | Rule |
|---|---|
| `derives from` | A name read on the right-hand side resolves to the latest visible binding in the nearest scope (then enclosing scopes). A binding never reads itself (`x = f(x)` reads the previous `x`). |
| `passes to f()` | The call target resolves uniquely by name (same file preferred, else exactly one match in the same Python-or-JS group); the argument position or keyword maps to the parameter. |
| `returned by f()` | Names in `f`'s `return` statements flow to the variable assigned from `f(...)`. |
| `imported value` | A read name found in a resolved local import expression maps to the single module-level binding of that name in the imported file. |

Limits: attribute/property flows (`self.x`, `obj.field`), aliasing, `import ... as` renames, class constructors, spread arguments, dynamic dispatch, and runtime values are not modeled. Only bindings with at least one relation become nodes; per-file (1,500 bindings) and graph (2,000 nodes / 4,000 edges) caps set `variable_evidence_truncated`.

## Adding a language

1. Select a maintained grammar from an approved source and check its license, upstream activity, ABI, and extension collisions.
2. Add a `LanguageSpec` with canonical grammar ID, display label, extensions, and category.
3. Add curated detection tests for compound filenames, ambiguous suffixes, and unsupported files.
4. Ensure the build provisions the parser and runtime loading remains cache-only.
5. Add a parser fixture covering normal syntax, malformed syntax, Unicode, and evidence line/byte ranges.
6. Add structural extraction only when grammar node types and name semantics are understood.
7. Add a resolver separately and report unresolved/ambiguous candidates honestly.
8. Update UI language coverage, docs, and analyzer versioning.

## Important ambiguities

- C and C++ headers can share `.h`; later detection may use project context and record confidence instead of a universal mapping.
- `.m` can be Objective-C or MATLAB. Current registry favors Objective-C for this extension; consider content/project context before expanding support.
- Vue/Svelte/HTML-like component files embed multiple languages. Full support requires layered parsing of template, script, and style regions with precise source-offset mapping.
- YAML/TOML/JSON/SQL/Terraform/Dockerfile are architecture-relevant inputs, but they should be treated as configuration/data parsers, not code-call analyzers.
