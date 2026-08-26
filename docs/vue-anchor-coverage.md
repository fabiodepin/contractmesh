# Vue / frontend anchor coverage (monorepo)

Observed in real S4 sessions: `completion_check` and structural relations lose
quality when Vue views and shared components are under-indexed.

> Change bindings on top of a weak Vue graph amplify noise. Fix collectors first.

## Curated Vue globs (shipped thin slice)

From `build_code_anchors.collect_vue_sources`:

| Pattern | Notes |
| --- | --- |
| `**/src/views/**/*.vue` | Nested views included (e.g. `views/email/EmailAuditView.vue`) |
| `**/src/components/**/*.vue` | Shared UI (e.g. `S4DataGrid`) |
| `**/src/system/components/**/*.vue` | Covered |
| `**/src/global/components/**/*.vue` | Covered |

PascalCase filenames only for **anchors** (`S4DataGrid.vue` yes; `index.vue` no).
IndexPolicy and `code_anchor_cap_per_repo` / per-repo overrides still gate.

## Structural import edges

When `index.structural_graph: true`, curated Vue SFCs contribute `imports` edges
from `<script setup>` only:

- Relative imports (`./`, `../`)
- Known aliases: `@/` → `src/`, `~/` → `src/`, `@components/` → `src/components/`
- `detail` holds the **resolved workspace-relative path** (same repo only)
- No template tag inference, no bare package imports, no cross-repo alias jumps

Proof bar (see `scripts/lib/test_vue_structural_anchors.py`):

```text
EmailAuditView.vue
  → S4DataGrid     (frontend/src/components/S4DataGrid.vue)
  → S4Dialog       (frontend/src/components/S4Dialog.vue)
  → S4FiltersPanel (frontend/src/components/S4FiltersPanel.vue)
```

Sibling monorepo paths with the same component name must not win resolution.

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
3. **Vue collectors / anchors** — this doc (**thin slice shipped**)
4. **Change bindings** — engine v0 available ([change-bindings.md](change-bindings.md)); wire consumers next

## Non-goals (explicitly out of this slice)

- Full Vue template parser
- Inferring components from tags without an import
- Semantic / embedding “similar component” matching
- Aggressive cross-repo heuristics
- Indexing every `.vue` under `node_modules` or storybook

## Related docs

- [Manifest reference](manifest-reference.md) — Vue patterns
- [Change-to-contract bindings](change-bindings.md) — after Vue coverage
- [Obligations model](obligations-model.md) — path obligations still work without anchors
- [Roadmap](../ROADMAP.md)
