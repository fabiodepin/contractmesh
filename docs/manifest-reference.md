# Workspace manifest reference

`contractmesh.yml` lives at the root of each project workspace. Use
`contractmesh init --here` to create it. The ContractMesh source checkout
has its own manifest for the [intent review workflow](intent.md).

Status labels in this document:

- **Active** — implemented in the current release
- **Planned** — documented direction; not enforced yet

## Minimal example

```yaml
name: example-app
mode: basic
workspace_mapping_version: v3
repos:
  - path: .
    name: app
docs:
  contracts:
    - docs/contracts
  adrs:
    - docs/adrs
  gaps:
    - docs/known-gaps.md
lint:
  require_owner: true
  require_ids: true
  require_valid_crosslinks: true
index:
  mode: allowlist
  include:
    - src/**
    - tests/**
    - docs/**
    - README.md
```

## Top-level fields

| Field | Status | Description |
| --- | --- | --- |
| `name` | Active | Workspace display name |
| `mode` | Active | Template mode (`basic`, `monorepo`, …) |
| `workspace_mapping_version` | Active | Manifest schema version |
| `repos` | Active | Indexed repositories (`path`, `name`) |
| `symbol_bindings` | Active | Select one eligible declaration for a document and symbol |
| `symbol_rules` | Active | Optional classifications scoped to a document path and symbol |
| `docs` | Active | Contract, ADR, and known-gap doc roots |
| `lint` | Active | Doc governance checks |
| `index` | Active | Index feature flags (see below) |
| `preflight` | Active | Preflight card thresholds (optional) |

## `repos`

Each entry maps a repository path relative to the workspace root:

```yaml
repos:
  - path: services/billing-api
    name: billing-api
  - path: .
    name: app
```

The indexer reads docs and code anchors from each listed repository.

## `docs`

```yaml
docs:
  contracts:
    - docs/contracts
  adrs:
    - docs/adrs
  gaps:
    - docs/known-gaps.md
```

Paths are relative to each repo root unless the repo path is `.`.

## `lint`

```yaml
lint:
  require_owner: true
  require_ids: true
  require_valid_crosslinks: true
```

Used by `contractmesh check` and maintainer doc lint scripts.

## `index` feature flags

```yaml
index:
  mode: allowlist   # required — no silent default
  include:
    - src/**
    - tests/**
    - docs/**
    - README.md
  structural_graph: false
  git_mining: false
  embeddings: false
  openapi: false
  drift: false
  adapters: []
  # Base cap for code/test anchors per repo (default 500). Excess is dropped after
  # sorting by anchor_type priority (controllers/services first), then weight.
  code_anchor_cap_per_repo: 500
  # Optional extra slots for documented references only (default 0).
  documented_anchor_reserve_per_repo: 100
  # Optional overrides for large repos (list form works with the YAML subset parser).
  code_anchor_cap_by_repo:
    - billing-api=1200
```

Boolean feature flags default to `false`. **`index.mode` is required** and has no
silent fallback.

`code_anchor_cap_per_repo` defaults to `500`. Raise it for large monorepos (e.g. `850`)
when curated collectors still exceed the cap. Truncation prefers high-signal
`anchor_type` values and higher document `weight`, not discovery order.

`code_anchor_cap_by_repo` overrides the default for named repos. Prefer this over raising
the global cap when only one or two repositories are outliers. Use `repo=N` list
entries (compatible with the built-in YAML subset) or a mapping if your loader
supports nested maps.

`documented_anchor_reserve_per_repo` accepts a non-negative integer. The default
of `0` preserves the original caps. The example allows up to 1,300 anchors in
`billing-api` and 600 in each other repository. Only [documented references](retrieval-model.md#resolving-documented-symbols)
can use those extra slots. Code and tests share the allowance in the repository
that owns the anchor. Multiple documents citing the same anchor use one slot.
Run `contractmesh sync` after changing the manifest, then `contractmesh status`
to see how many extra slots each repository used.

Curated Vue SFCs (`vue_component`) are indexed from `src/views/**/*.vue`,
`src/components/**/*.vue`, `src/system/components/**/*.vue`, and
`src/global/components/**/*.vue` (PascalCase filenames only). When
`structural_graph` is on, `<script setup>` imports among those trees become
`imports` edges with a resolved same-repo path in `detail`. See
[vue-anchor-coverage.md](vue-anchor-coverage.md).

Java code anchors also include curated persistence layers (`/repository/`,
`/jooq/`, `/mapper/`, `/specification/`) in addition to controllers/services.
TypeScript also indexes `src/system/types/**` and `src/global/types/**` as
`ts_type` (exported `type` / `interface` symbols), plus common Node/Express
patterns (`*-router.ts`, `*-repository.ts`, `*-middleware.ts`, `*-factory.ts`,
`config.ts`, and one-level `src/<module>/index.ts` barrels).

### Optional change proposals

`index.spec_driven` accepts a block list of distinct provider names
(`spec-kit`, `kiro`, `openspec`). Omit the key to disable proposal ingestion.
Each provider also needs paths allowed by the existing index policy. A
provider never extends the allowlist. Add these entries to your existing
`index` section, preserving any other include rules.

```yaml
index:
  mode: allowlist
  include:
    - docs/**
    - src/**
    - specs/**
    - web:.kiro/specs/**
    - openspec/changes/**
  spec_driven:
    - spec-kit
    - kiro
    - openspec
```

The scoped pattern assumes a declared repository named `web`. Use
`.kiro/specs/**` for workspace-level Kiro proposals. Keep these paths out
of `docs.contracts`. See [supported layouts and extraction](spec-driven.md#enable-proposal-indexing).

## Index security model

ContractMesh supports allowlist and denylist indexing policies.

New workspaces use an explicit allowlist by default. Denylist mode is available
only when deliberately configured.

### Allowlist — default for new workspaces

Templates and `contractmesh init` emit allowlist manifests with an explicit
`include` list.

```yaml
index:
  mode: allowlist
  include:
    - src/**
    - tests/**
    - docs/**
    - README.md
  exclude:
    - secrets/**
```

That starter list is intentional for a generic template. Unconventional layout
roots are **not** indexed automatically — for example `app/`, `lib/`,
`packages/`, `services/`, `cmd/`, and `internal/`. Add them to `include` when
they contain code or docs you want ContractMesh to analyze.

Use `contractmesh index --show-policy`, `contractmesh index --explain PATH`, or
`contractmesh status` after the first index to confirm what is in scope.

`--explain` and MCP `explain_index_path` distinguish three questions.

1. `allowed` reports whether the current policy permits reading the path.
   Blocked paths return immediately without exposing saved symbols.
2. `collector_eligible` checks the regular collector patterns before anchor
   limits and supplemental discovery. A documented reference can bring an
   otherwise ineligible source into the index.
3. `indexed_as` reports the actual artifact in the last manifest, including
   the distinction between `test_anchor` and `code_anchor`. For active
   `change_spec` files it also reports proposed requirements, criteria and
   references from the last build. `indexed_symbols`
   lists the saved names in that file. A partial file can have fewer anchors
   than declarations. `referenced_symbols` identifies supplemental discoveries.

`index_state` is `present`, `absent`, `missing` or `unreadable`. An eligible
file without a saved entry has `indexed_as: null` and
`why_not_indexed: absent_from_last_index`. This alone cannot identify the
cause. Check `index_generated_at` and run `contractmesh sync` after source
or policy changes. Explaining a path does not rebuild the index.

Allowlisting a path does not automatically create a search document. Config
files, Prisma SQL, and most TypeScript sources are security/review boundaries
unless a collector indexes them.

### Include pattern semantics

| Pattern | Meaning |
| --- | --- |
| `package.json` | Workspace-root file only |
| `/package.json` | Same (explicit root form) |
| `**/package.json` | Any depth |
| `*.pem` | Any path segment (wildcard basenames) |
| `server/src/` | Directory and everything under it |

Bare exact names in `index.include` / `index.exclude` are **root-relative** for
security clarity. Use `**/name` when any depth is intended.

Monorepo example (repo-scoped globs are relative to that repo path):

```yaml
index:
  mode: allowlist
  include:
    - docs/**
    - README.md
    - billing-api:src/**
    - billing-api:tests/**
    - admin-web:src/**
```

### Denylist — only when deliberately configured

Denylist indexes everything in scope except matches of `index.exclude`,
`.contractmeshignore`, and engine defaults. Configure it only deliberately:

```yaml
index:
  mode: denylist
```

| Field | Status | Description |
| --- | --- | --- |
| `index.mode` | Active | **Required.** `allowlist` or `denylist` — no silent default |
| `index.include` | Active | Required and non-empty when `mode: allowlist` |
| `index.exclude` | Active | Extra paths removed after include (both modes) |

`.contractmeshignore` remains an extra denylist layer on top of manifest rules.

**Fail-closed:**

- A workspace without an explicit `index.mode` is invalid.
- In allowlist mode, at least one `include` rule is required.
- ContractMesh fails closed instead of falling back to broader indexing.

Evaluation order:

```text
repos + docs roots (manifest)
→ include globs (allowlist mode only)
→ exclude globs (manifest)
→ .contractmeshignore
→ DEFAULT_IGNORE_PATTERNS (engine baseline)
```

Paths are workspace-relative unless written as `repo_name:glob` (repo-relative).
Globs support `*`, `?`, `**`, and trailing `/` for directories.

Debug:

```bash
contractmesh index --show-policy
contractmesh index --explain src/example.py
```

MCP: `explain_index_path`, and `index_status` includes `index_policy`.

## Additional Python packages

For layouts outside `src` and `tests`, set `index.python_roots` to a list
of repository-relative directories such as `contractmesh` and `scripts/lib`.
Paths still have to pass the index policy. Public classes become source
anchors. Files under test directories and names matching `test_*.py` or
`*_test.py` are treated as tests.

## `preflight` (optional)

```yaml
preflight:
  high_min_score: 6
  medium_min_score: 3
  soft_block_enabled: true
  soft_block_require:
    - HIGH
```

To include fundamental contracts, add a list of IDs under
`preflight.intent_contracts`. This requires [section bindings](intent.md)
alongside the contract. Risk scoring and soft-block settings remain optional. See
`contractmesh.yml` in the tool repo tests or templates for defaults.

### Compound names in task selectors

Use `preflight.intent_compounds` when one product name contains another.
Add the list to your existing `preflight` section. The default is empty.

```yaml
preflight:
  intent_contracts:
    - DEMO-001
  intent_compounds:
    - Atlas Cloud
```

Each name must contain at least two words and be unique after normalization.
Case and accents are ignored. Spaces, hyphens and underscores separate words.
The names apply across the workspace. A task selector cannot start or end
inside a name. Explicit categories, paths and symbols remain independent.
Repeat any pending plan review after changing the list. See
[examples of matching requests](intent.md#keep-compound-names-together).

## `symbol_bindings`

Run `contractmesh doctor --symbols` to inspect unresolved candidates. When
a contract describes a specific declaration, you can give its exact path
and record the evidence for that choice. For example, a job contract might
describe the interface used by the dispatcher.

```yaml
symbol_bindings:
  - document: docs/contracts/jobs.md
    symbol: Apply
    target: worker/internal/queue/worker.go
    qualified: Worker.Apply
    evidence: The dispatcher calls Apply through the Worker interface.
```

Use one entry per document and symbol. Supply `document`, `symbol`, `target`
and a single line of `evidence`. Paths are workspace-relative and names are
case-sensitive. For a bare Go method, include the receiver or interface in
`qualified`. For an exact declaration, including a nested Java type or
Go field such as `Job.Key`, put the full name in `symbol` and omit
`qualified`. A TypeScript module name alone cannot bind an export.
A document and symbol pair can appear only once across `symbol_bindings`
and `symbol_rules`.

The target must match exactly one declaration found by the reference scan
under the current index policy. The binding takes precedence over import
evidence in that document. It grants no file access or extra anchor capacity.
After editing, run `contractmesh sync` and `contractmesh doctor --symbols --json`.

- Check `resolutions` for the chosen anchor, origin, source and evidence.
- A moved, excluded or mismatched target leaves the reference unresolved
  with `invalid_binding`. If several candidates remain, it also counts as
  ambiguous. A full repository reports `capacity`.
- `unused_symbol_bindings` lists zero-based indices whose document or
  reference was absent. Check for renamed documents or removed mentions.

## `symbol_rules`

Use a rule to explain a name that belongs to another system or to correct
a classification. Each rule targets one exact workspace-relative Markdown
path and one case-sensitive symbol. The evidence is plain text. ContractMesh
does not fetch a URL or open another checkout to apply a rule.

```yaml
symbol_rules:
  - document: docs/contracts/billing.md
    symbol: InvoiceClient
    category: external
    provider: Billing SDK
    evidence: Billing SDK 2.4 defines InvoiceClient in its public client API.
  - document: docs/contracts/ui.md
    symbol: CompactGrid
    category: design_reference
    evidence: The layout guide uses CompactGrid as a visual example.
```

- Require `document`, `symbol`, `category` and `evidence`. Include `provider`
  for external names. Write a single line per field using the subset above.
- Supported categories are `external`, `field`, `model`, `literal`, `translation`,
  `design_reference`, `label`, `configuration`, `header`, `absence` and
  `unclassified`. Use `unclassified` to withdraw a misleading inference.
- A rule starts as `configured`. After someone reviews the evidence, they
  can add both `reviewed_by` (reviewer identifier) and `reviewed_on`
  (YYYY-MM-DD). The `reviewed` label records that declaration. Git history
  provides the audit trail. The CLI does not verify reviewer identity.
- Rules are advisory. They cannot select a candidate in a tie, create a
  link, override a real declaration, suppress explicit drift or promote
  the document's trust level. The index policy still controls source reads.
- Invalid fields, wildcard paths, duplicate targets and incomplete reviews
  fail validation. After a sync, `contractmesh doctor --symbols` lists
  zero-based indices of unused rules. Check for moved documents, resolved
  names or structural issues before removing a stale rule.

Run `contractmesh sync` after editing the manifest. Inspect the original
automatic classification in `issues[].inference` with
`contractmesh doctor --symbols --json`.

## Related docs

- [Security and privacy](security-privacy.md) — index boundary, allowlist default, denylist deliberate
- [Workspace conventions](ai/workspace-conventions.md)
- [Roadmap](../ROADMAP.md) — trust and indexing direction
