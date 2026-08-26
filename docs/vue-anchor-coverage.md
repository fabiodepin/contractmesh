# Vue / frontend anchor coverage (monorepo)

Observed in real S4 sessions: `completion_check` and structural relations lose
quality when Vue views and shared components are under-indexed.

> Change bindings on top of a weak Vue graph amplify noise. Fix collectors first.

## Current curated Vue globs (today)

From `build_code_anchors.collect_vue_sources`:

| Pattern | Notes |
| --- | --- |
| `**/src/views/*.vue` | **Top-level only** — nested `views/report/SalesView.vue` is missed |
| `**/src/system/components/**/*.vue` | Covered |
| `**/src/global/components/**/*.vue` | Covered |
| `**/src/components/**/*.vue` | **Not curated today** |

PascalCase filenames only (`S4DataGrid.vue` yes; `index.vue` no).

That matches many Fortigate-style layouts poorly when the app uses:

```text
frontend/src/views/**
frontend/src/components/**
```

and shared pieces such as `S4DataGrid`, `S4Dialog`, `S4FiltersPanel`.

## Why this ranks above change-bindings

```text
SalesReportView.vue
    ↓  (needs a real code_anchor + relations)
FE-UI-SHELL-001 §4 / §11 / §15
```

Without anchors and structural edges, `related_anchors`, preflight, and any future
`resolve_change_bindings` reason from incomplete evidence. Explicit path
obligations (`frontend/src/views/**`) still work for `completion_check`, but
symbol/structural quality stays weak.

## Priority (after wild completion_check use)

1. **Real obligations on S4** — prove `completion_check` for `frontend/src/views/**`
2. **Zero-obligation transparency** — `verification: no_applicable_obligations` (**done**)
3. **Vue collectors / anchors** — this doc (next engineering slice)
4. **Change bindings** — only after Vue graph is credible

## Thin slice when implementing

1. Expand curated globs (manifest-documentable or code defaults):
   - `**/src/views/**/*.vue`
   - `**/src/components/**/*.vue` (or workspace-configured include)
2. Keep PascalCase gate unless a workspace opt-in says otherwise
3. Respect `code_anchor_cap_per_repo` / per-repo overrides (Vue trees can explode)
4. Structural edges: view → shared S4\* components (import edges) when
   `structural_graph` is on
5. Tests with a small fixture (`views/report/XView.vue` + `components/S4DataGrid.vue`)
6. `contractmesh index --explain` should report `indexed_as: vue_component` for
   nested views

IndexPolicy still gates reads. Expanding collectors does not bypass allowlist.

## Non-goals (for this slice)

- Indexing every `.vue` under `node_modules` or storybook
- Semantic “similar component” matching
- Replacing allowlist with “index all of frontend”

## Related docs

- [Manifest reference](manifest-reference.md) — current Vue patterns
- [Change-to-contract bindings](change-bindings.md) — after Vue coverage
- [Obligations model](obligations-model.md) — path obligations still work without anchors
- [Roadmap](../ROADMAP.md)
