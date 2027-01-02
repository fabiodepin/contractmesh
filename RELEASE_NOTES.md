# ContractMesh Release Notes

## v0.7.0

### Find decisions before the first edit

- Run `uvx contractmesh demo` or `contractmesh demo` to try the temporary
  catalog, compare cache keys and see a simulated pre-edit pause.
- Preview [optional hooks](docs/agent-integrations.md) for Codex, Claude Code
  and Cursor. These local adapters surface context and can pause recognized
  writes. A matching, locally verified MCP plan assessment avoids a
  repeated pause. Coverage depends on events and explicit bindings.
- Enable `--record` explicitly to count local tasks and interruptions.
  Label pauses with `agent-hooks feedback`. No remote collection.
- Export a Spec Kit extension or a companion skill for use with Superpowers.
  Review each integration before enabling it.
- Preview applicable contract obligations for planned paths in the CLI,
  MCP preflight and supported editor hooks, including files yet to be created.
- Static reference checks ignore imports inside comments and string examples.
  The check establishes a reference. Use a test to verify runtime behavior.

### Upgrade

Run `pipx upgrade contractmesh`, refresh with `contractmesh sync --force`
and `contractmesh check`, then restart the MCP client. Existing projects
keep their current settings. Refresh any preview Codex configuration to
include the post-tool event. No client hooks are installed on upgrade.
If you use `*.obligations.yml`, review [the supported format](docs/obligations-model.md).
The workspace check now reports malformed rules, including empty reference
lists and invalid severities. Correct them before running a PR check.

## v0.6.1

### Find the right contract before editing

- Search favors nearby terms and table definitions over navigation links.
  Preflight fills up to eight suggestions with current, accessible evidence
  after setting aside contracts already required for review.
- A linked Java type's OpenAPI name or title can help locate a contract.
  For two-word labels, search also recognizes reversed words or an inserted
  `com` or `with` when the contract supports the match. These suggestions
  preserve the contract's trust level.
- [Configure compound names](docs/intent.md#keep-compound-names-together)
  with `preflight.intent_compounds` to avoid triggering a review on part
  of a product name. A separate mention or an explicit category, path
  or symbol can still trigger the review. Repeat pending plan reviews
  after changing the list.

### Upgrade

Existing configurations remain valid. For pipx, run `pipx upgrade contractmesh`.
Check that hooks and MCP clients use the updated installation. Run
`contractmesh sync --force` and `contractmesh check` in each workspace,
then restart the MCP server. Older clients ignore the compound name setting.

## v0.6.0

### Check team decisions before editing

- Describe the request with `contractmesh intent --task` or
  `preflight_change(task=...)` before you know which files to change.
  [Bind confirmed contract sections](docs/intent.md#configure-another-workspace)
  to tasks, categories, paths or symbols with `preflight.intent_contracts`.
  Review the applicable rules and linked architecture decisions with your agent.
- Search can surface evidence inside Markdown tables. If a request appears
  to change partially documented behavior, `behavior_review` can point to
  the relevant passage. This hint leaves risk and obligations unchanged.
- Use [`review_intent`](docs/intent.md#review-a-plan-in-one-call) to compare
  a plan with the selected rules. Submit the plan and cited assessments
  together with `plan_review` or the CLI's `--plan-review`. Clients can also
  request a review packet first and supply feedback separately.
- After editing, pass the baseline to `completion_check` and review the
  actual files with fresh evidence. The agent assesses alignment. A reviewer
  still decides whether to change a rule.
- [`contractmesh decision`](docs/intent.md#keep-a-record-of-a-human-decision)
  previews a declaration of an existing human decision. It accepts links
  and local GitHub, Bitbucket or Jira exports. Only `--write` appends a
  record. ContractMesh does not verify the approver's identity.

### Upgrade

Run `pipx upgrade contractmesh`, then `contractmesh sync --force` and
`contractmesh check` in each workspace. Restart the MCP server. Existing
configurations remain valid. To refresh the optional agent instructions,
run `contractmesh agents init` and review the diff.

## v0.5.1

### Python limits in pull requests and draft contracts

- [PR checks](docs/pull-requests.md#changes-to-limit-enforcement) now
  flag a direct return that bypasses a previously enforced Python maximum,
  even if the PR also lowers the constant. An unsupported replacement
  leaves a coverage gap for review.
- [Bootstrap](docs/bootstrap-with-ai.md#python-pagination-example-051)
  links simple Python pagination tests to the method and constant they
  exercise. It preserves distinct assertion lines for repeated results
  and finds tests under `src/` as well as in mirrored test directories.
- Draft previews can check a cited call such as `page_size(501)` against
  a simple `min` expression. A supported example still needs human review.
- The [reproducible PR demo](docs/pr-demo.md) shows why a change to the
  contract itself can require review even when CI passes.

### Upgrade

Run `pipx upgrade contractmesh`, then `contractmesh sync --force` and
`contractmesh check` in each workspace. Restart your MCP server. Existing
contracts and index policies can stay in place.

## v0.5.0

### See what was checked and what still needs review

- [PR checks](docs/pull-requests.md) report coverage and gaps for each
  changed path. Comparisons include changes to the enforcement of a limit.
  A possible rename can request review while leaving a coverage gap open.
- [Review a PR with your IDE agent](docs/pr-reviews.md) using
  `contractmesh pr check --base origin/main --agent --json` or
  `review_pull_request`. The agent can classify the relevance of each
  citation separately from its opinion about the change. Neither a citation
  nor a classification counts as a completed behavioral check.
- Optional PR comments and local review exports help teams share findings
  and identify recurring review requests. Publishing comments requires
  separate setup.
- [Draft verification](docs/bootstrap-with-ai.md#independent-review) checks
  claims against cited lines, supports concrete inputs and can prepare an
  independent review. [Spec validation](docs/spec-driven.md) covers more
  quantities, durations and symbol references.

### Upgrade from 0.4.0

Run `pipx upgrade contractmesh`, then `contractmesh sync --force` and
`contractmesh check` in each workspace. Restart your MCP server. Regenerate
agent briefs before submitting feedback. Keep the existing workspace policy
and review gaps even when the CI job passes.

## v0.4.0

### From existing code to reviewed contracts

Start with a codebase that has no written contracts. Your IDE agent can now
draft a rule from code and test assertions, cite the lines behind it and
flag missing test evidence. Once your team adopts a contract, you can check
proposed changes against it before implementation and during pull requests.

### Upgrade from 0.3.0

For a pipx installation, run `pipx upgrade contractmesh`. From each workspace
root, run `contractmesh sync --force` and `contractmesh check`, then restart
the MCP server. Keep your existing `contractmesh.yml` and `.contractmeshignore`.
The new index uses different chunk filenames. Public document and chunk IDs
stay the same.

### Draft contracts with your IDE agent

- `contractmesh bootstrap --agent --top 5` and MCP `bootstrap_review` group
  and rank evidence from code and tests. Add `--git-history 200` to include
  [local Git history](docs/bootstrap-with-ai.md#local-git-history) in the ranking.
- `contractmesh bootstrap --draft GROUP_ID` and MCP `bootstrap_draft` provide
  a proposal template and preview Markdown. ContractMesh checks the source
  snapshot and cited locations. Reviewers verify the meaning and run the tests.
  Only the CLI can [save a draft](docs/bootstrap-with-ai.md#draft-one-contract)
  with `--save`. Adoption remains a separate human decision.

### Review proposals and pull requests

- [Enable Spec Kit, Kiro or OpenSpec](docs/spec-driven.md#enable-proposal-indexing)
  in `index.spec_driven` and allow the relevant paths. Proposals retain
  `proposed` trust. `contractmesh spec validate PATH` and `validate_change_spec`
  resolve references and flag potential conflicts with documented limits.
- `contractmesh pr check --base origin/main` evaluates obligations, changed
  proposals and supported code limits against the destination branch. The
  [GitHub and Bitbucket examples](docs/pull-requests.md#configure-ci) use
  the PyPI package. Add `--fail-on-conflict` to block potential conflicts.
  A `not_assessed` result means no supported comparison or obligation ran.
- After a merge, `contractmesh spec suggest-promotions` and
  `suggest_spec_promotions` suggest decisions to document for human review.

### Indexing and MCP setup

- [Chunk integrity checks](docs/retrieval-model.md#chunk-integrity) detect
  filename collisions and mismatched content. The optional
  `index.documented_anchor_reserve_per_repo` setting makes room for code and
  tests cited in documentation. Its default of zero preserves existing caps.
- Symbol resolution uses document context and local evidence across Java,
  Go, TypeScript and Vue to distinguish declarations, external references
  and labels.
- `contractmesh mcp config --client CLIENT` prints [client settings](docs/mcp-clients.md#generate-settings)
  for Cursor, Claude Code, Claude Desktop and Codex without editing files.

## v0.3.0

### Upgrade

For pipx installations, run `pipx upgrade contractmesh`. Existing indexing
policies still apply. Git hooks and changes to `AGENTS.md` are opt-in.

If an earlier wheel left your workspace without `.contractmeshignore`,
run `contractmesh init --here` without `--force` to add it. Review the
resulting changes before syncing. Existing ignore files are preserved.

Run `contractmesh sync --force` in each workspace to rebuild the index,
then restart your MCP client or server.

### Workspace automation

- `contractmesh sync` builds or refreshes the index and reuses a healthy,
  unchanged index for up to 24 hours. It includes uncommitted changes.
- `contractmesh hooks install` syncs after local commits, checkouts, merges
  and rewrites. `contractmesh agents init` manages a section of `AGENTS.md`
  and preserves instructions outside that section. See [automation](docs/automation.md).

### Links from documentation to code and tests

- The index looks for documented Java declarations, React components, PHP
  types and qualified Go methods within the workspace policy. References
  to indexed tests link directly to the tests.
- Imports and [document-specific bindings](docs/manifest-reference.md#symbol_bindings)
  can distinguish declarations that share a name. Context checks keep labels
  and intentional absences from creating misleading links.
- Evidence ranking considers each document separately and exposes ties.
  `impact_analysis` and `preflight_change` distinguish inferred local uses
  of Go dependencies from the declarations in those dependencies.
- Nested Vue views and components are indexed. With `structural_graph`
  enabled, `<script setup>` imports can resolve within the same repository.
  See [Vue coverage](docs/vue-anchor-coverage.md).

### Review and verification

- Start with `contractmesh doctor --symbols --pending` or the MCP tool
  `symbol_diagnostics()`. Inspect [explained references](docs/retrieval-model.md#reviewing-symbol-references)
  by source, including inferred evidence, [project rules](docs/manifest-reference.md#symbol_rules)
  and recorded human reviews. `status` and `index_status` report both totals.
- [Change bindings](docs/change-bindings.md) connect explicit paths and
  symbols to contract sections that require review. Preflight, documentation
  impact and pull request analysis use these bindings.
- `completion_check` reports `applicable_obligations` and `verification`,
  making it clear when a passing result covered zero obligations.

In a [workspace with existing contracts](README.md#symbol-resolution-results),
85 of 119 previously unlinked names gained code or test targets. The other
34 names accounted for 38 explained references. No references remained pending.

### Packaging and maintainer fixes

- Both templates now include `.contractmeshignore` in the wheel and source
  distribution. The Python package reports the same version as the release.
- The PyPI description uses versioned links for documentation and both GIFs.
- The MCP smoke script runs the retrieval tests as Python modules, so
  package-relative imports work from a clean checkout.
- Pull requests and releases share checks for version consistency, rendered
  documentation and clean installs on Python 3.10–3.12. The publish job uses
  the same wheel and source archive that passed those checks.

## v0.2.0

- Introduced [contract obligations](docs/obligations-model.md) and the
  `completion_check` MCP tool for reviewing changed paths.
- `preflight_change` added support for paths and contract IDs.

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
