# ContractMesh Release Notes

## Unreleased

- **documentation_impact consumes change bindings** — when a workspace is available,
  `compute_documentation_impact` calls `compute_change_bindings` and merges
  explicit `required_review` into `required_reviews[]` / `explicit_binding`
  reasons (high confidence, soft_block). No second matcher, no structural
  fallback, no `anchor_unresolved` promotion. Proof bar mirrors the engine
  fixture (`SalesReportView` → §4/§11/§15; `UnrelatedView` → none).
- **Change bindings engine (v0)** — `resolve_change_bindings` /
  `compute_change_bindings` map `paths_changed` / `symbols_changed` to explicit
  contract section bindings (`*.bindings.yml`) with `required_review` only.
  No structural/semantic fallback; IndexPolicy-scoped; deterministic. Proof bar:
  `SalesReportView` → `FE-UI-SHELL-001` §4/§11/§15; `UnrelatedView` and sibling
  repo → none. See [docs/change-bindings.md](docs/change-bindings.md).
- **Vue thin slice (views/** + components/**)** — curated `vue_component` anchors
  now include nested `src/views/**` and `src/components/**` (plus existing
  system/global). With `structural_graph`, `<script setup>` imports resolve to
  same-repo paths (`detail`) for aliases `@/`, `~/`, `@components/` and relative
  imports. Proof bar: `EmailAuditView` → `S4DataGrid` / `S4Dialog` /
  `S4FiltersPanel` without sibling-repo false positives. See
  [docs/vue-anchor-coverage.md](docs/vue-anchor-coverage.md).

## v0.1.9

- **Configurable code-anchor cap** — `index.code_anchor_cap_per_repo` (default
  `500`) controls how many code/test anchors are kept per repo. Excess is
  truncated after sorting by `anchor_type` priority (controllers/services first)
  and document `weight`, not discovery order. Truncation stats appear in
  `build_stats.code_anchors_truncated`.
- **Curated Vue SFC anchors** — PascalCase components under `src/views/*.vue`,
  `src/system/components/**`, and `src/global/components/**` are indexed as
  `vue_component`. `index --explain` reports curated vs skipped `.vue` paths.
- **Broader Java/TS curations** — Java anchors also collect repository/jOOQ,
  mapper, and specification paths (still skipping bulk DTO/model/payload trees).
  TypeScript collects `system/types/**` and `global/types/**` (`export type` /
  `interface` → `ts_type`). Truncation still prefers controllers/services/
  repositories first.
- **Node/Express TS patterns** — curated globs for `*-router.ts`,
  `*-repository.ts`, `*-middleware.ts`, `*-factory.ts`, `config.ts`, and
  one-level `src/<module>/index.ts` barrels (generic backend layouts, not
  product-specific). Also recognizes `export async function` symbols.
- **Per-repo anchor caps** — `index.code_anchor_cap_by_repo` overrides the
  default `code_anchor_cap_per_repo` for named repositories
  (`- billing-api=1200`). Keeps small repos lean while allowing large API trees.

## v0.1.8

- **Brownfield-safe `init`** — default `contractmesh init` no longer writes
  example code, tests, or demo contracts/ADRs into an existing project.
  It creates `contractmesh.yml`, `.contractmeshignore`, empty knowledge
  directories, a blank `docs/known-gaps.md` (no fake gap IDs), and `.gitignore`
  updates only.
- **`--with-examples`** — explicit opt-in for the full scaffold demo
  (`src/example.py`, `tests/test_example.py`, example contract/ADR). Use for
  smoke tests and empty demo workspaces, not for real repositories.
- **Brownfield awareness** — init infers `name` from the directory, reuses
  existing ADR/contract paths when present (e.g. `docs/adr` instead of creating
  `docs/adrs`), and prints candidate allowlist roots (`server/**`, `prisma/**`,
  …) without auto-adding them.
- **Root-relative bare includes** — `package.json` / `vite.config.ts` in
  `index.include` match the workspace root only; use `**/package.json` for any
  depth. Wildcard basenames such as `*.pem` still match anywhere.
- **Allowlist ≠ indexed artifact** — `index --explain` now reports `indexed_as`
  / `why_not_indexed` so operators see when a path is readable but not collected
  as a doc or code anchor (config, SQL, non-curated `.ts`, …).
- **Nested `*/src` TypeScript discovery** — curated TS anchors also look under
  `server/src`, `frontend/src`, etc., not only `./src`.
- **Manifest `docs:` paths** — ADR/contract collection and kind inference follow
  configured roots (including `docs/adr`).
- **`--show-policy` honesty** — before an index walk, `stats` is `null` with a
  note instead of ambiguous zeros.

## v0.1.6

- **Allowlist-first index security** — `index.mode` is required (`allowlist` or
  `denylist`); no silent default. New workspaces use an explicit allowlist by
  default; denylist is available only when deliberately configured. `init`
  states that only configured paths are analyzed or exposed through MCP.
- **Fail-closed validation** — missing `index.mode` or allowlist with empty
  `include` fails `check` / `index`. Evaluation order: include → exclude →
  `.contractmeshignore` → engine defaults. Repo-scoped patterns: `repo_name:glob`.
- **IndexPolicy** — single gate for search index, code anchors, structural
  graph, OpenAPI discovery, and doc validation (with directory pruning).
- **Explainability** — `contractmesh index --explain PATH`,
  `contractmesh index --show-policy`, MCP `explain_index_path`, and
  `index_policy` stats on index summary / `index_status`.

## v0.1.5

- **Deprecation metadata** — `docs_drift_check` returns `deprecated`,
  `replacement=documentation_impact`, `replacement_cli`; CLI `docs drift`
  warns on stderr.
- **Reason provenance** — optional `source.{repo,path,symbol,line}` on evidence.
- **`confirmation_kind`** — `structural` | `semantic` under public `state=confirmed`.
- **`core_documentation_impact()`** — contract helper so engine/CLI/MCP/preflight/
  `pr_impact` can assert identical core fields.

## v0.1.4

- **`documentation_impact`** — evidence-based docs review model (`none` /
  `possible` / `confirmed`) with typed evidence kinds, separate `confidence`
  and `enforcement`. Consumed by `preflight_change`, `pr_impact`, CLI
  `docs impact [--diff]`, and MCP `documentation_impact`.
- **`docs_drift_check`** kept as a deprecated alias of the same analysis.
- Confirmed state is never raised solely because code changed and a linked
  doc did not.

## v0.1.3

- **Related-anchor ranking** — prefer front-matter `related_anchors` and
  behavioral types (controller/service/page) over entities in `fetch_hits`.
- **Impact density** — cap/rank code anchors (soft caps for entity/multitenancy).
- **Primary-symbol tests** — `related_tests` / preflight require the target
  symbol when provided (drops tangential tests).
- **Honest index status** — `embedding_status=disabled` when embeddings are off;
  OpenAPI/embeddings hints; discover common OpenAPI filenames while indexing.

## v0.1.2

- **`impact_analysis` noise reduction** — soft IDF on query tokens, relative
  seed-score cutoff, expand `related_contracts` only from the strongest seed
  contract, keep `known_gaps` as dedicated gap docs (not every contract with
  gap IDs), and raise the bar for token-only test matches.
- Regression coverage in `scripts/lib/test_impact_analysis_noise.py`.

## v0.1.1

- Cross-repo fallback when linking contract/ADR symbols to code anchors (monorepo
  docs at workspace root → symbols in child repos)
- Java class extractor accepts modifiers such as `final` / `sealed`
- Broader Java path hints (`/service/` singular, util/entity/support types)
- Gap ID extraction no longer treats `*-CONTRACT-*` ids as known gaps
- Frontend drift check receives repo list and looks for common HTTP client module names
- TypeScript anchors for `*Page` / `*Store` and common `api-client` / `http` modules
- Pin MCP extra to `mcp>=1.2.0,<2` (mcp 2.x removed `mcp.server.fastmcp` / FastMCP)

## v0.1.0

First public release of ContractMesh as an **installed tool** with **external
workspaces**.

### What changed

ContractMesh is no longer a repository you clone to host your projects inside.
Install the CLI and run it in any existing project:

```bash
pipx install "contractmesh[mcp]"
cd ~/projects/my-project
contractmesh init --here
contractmesh index
contractmesh status
contractmesh check
contractmesh mcp
```

### Highlights

- **Installed CLI** — `pipx install "contractmesh[mcp]"` (MCP extra required for `contractmesh mcp`)
- **External workspace** — `contractmesh init --here` in your real project
- **Layout** — index and generated artifacts under `.contractmesh/`
- **Commands** — `init`, `index`, `status`, `check`, `graph`, `mcp`, `doctor`,
  `bootstrap --suggest`, `self check`
- **`contractmesh.yml`** — single workspace manifest (no `scripts/repos.conf`)
- **MCP server** — `fetch_hits`, `impact_analysis`, `index_status`,
  `related_tests`, `preflight_change`, and more
- **Code anchors** — Java, TypeScript, Go, Python, YAML
- **Test anchors** — common test locations
- **Trust** — bootstrap suggestions are draft-only; humans confirm contracts
- **Regression tests** — `tests/fixtures/basic-workspace/` with `example-app`
- **Release gate** — `contractmesh check --release` (maintainer/CI smoke in source checkout only)

### Removed from v0.1 public surface

- Bundled demo workspace inside the tool repository
- `contractmesh demo` command
- `scripts/repos.conf` manifest fallback
- `docs/generated/` runtime layout (replaced by `.contractmesh/`)

### Limitations

v0.1.0 does not include vector databases, hosted UI, SaaS, or autonomous agent
behavior. Embeddings remain optional and off by default. The local index is the
context boundary for MCP clients — use `.contractmeshignore` for secrets and
sensitive paths.
