# Change-to-contract bindings (diff → confirmed knowledge)

Today `documentation_impact` and related surfaces often answer a soft question:

> Which documentation *might* be related to this change?

That produces noise (unresolved anchors, broad possible-impact lists) even when the
index is sound. The sharper question is:

> Which **confirmed** knowledge **explicitly declares** that it governs this part
> of the code?

This document describes the **change-binding** layer —
`resolve_change_bindings` — shared eventually by `preflight_change`,
`documentation_impact`, `completion_check`, and (later) `reanchor_check`.
No separate inference engine per consumer.

> From “maybe related” to “this change touches this confirmed rule.”

## Status

| Layer | Status |
| --- | --- |
| Engine v0 (`resolve_change_bindings` / `compute_change_bindings`) | **Available** — explicit path + symbol only |
| Wire into `documentation_impact` / preflight | **Available** — consumes engine; no second matcher |
| Structural relation (layer 2) | Deferred — measure explicit precision in S4 first |
| Semantic | Advisory only; never alone for `required_review` |

Proof bar: `scripts/lib/test_change_bindings.py`,
`scripts/lib/test_documentation_impact_bindings.py` +
`tests/fixtures/change-bindings-workspace/`.

## Why this axis (after Vue)

| Capability | Status | Why |
| --- | --- | --- |
| Real S4 obligations | Use | Prove `completion_check` on `frontend/src/views/**` |
| Zero-obligation transparency | Available | Validate / correct in the wild |
| Vue structural anchors | Closed (thin slice) | Credible same-repo import edges |
| **Change bindings v0** | **Available** | Engine + `documentation_impact` consumer |
| Structural bindings | Layer 2 | Incremental gain; avoid masking FP |
| `reanchor_check` | Parked | Needs operational evidence of context degradation |

## Matching priority (highest first)

| Rank | Binding | Confidence | Thin slice (v0)? | Can drive `required_review`? |
| --- | --- | --- | --- | --- |
| 1 | **Explicit path** — contract declares paths/patterns it governs | `high` | **Yes — only input** | Yes |
| 2 | **Symbol** — contract references symbols the diff touches | `high` | **Yes — only input** | Yes |
| 3 | **Structural relation** — changed file imports/uses governed code | `medium` / `high` | **No — layer 2** | Later; never in v0 `required_review` |
| 4 | **Semantic similarity** | `low` / advisory | No | **Never alone** |

### Discipline: strong evidence first

```text
paths_changed + symbols_changed
        ↓
explicit path bindings
explicit symbol bindings
        ↓
contract + section
        ↓
required_review
```

**Layer 2 (after measuring v0):** structural edges → typically
`recommended_review` first; promote to `required_review` only when the collector
is deterministic **and** precision is proven separately.

Why defer structural even with better Vue anchors: mixing layers early hides
false positives. Ship and score explicit bindings alone; then measure the
incremental gain from the graph.

Semantic similarity is fallback/advisory only. It must never produce
“obrigatório revisar” by itself.

### Proof bar (v0)

| Rule | Required |
| --- | --- |
| Same input → same bindings | Yes (deterministic order + identity) |
| `required_review` only from explicit binding | Yes |
| Zero semantic inference | Yes |
| Zero structural fallback | Yes |
| `anchor_unresolved` never promotes impact | Yes (engine ignores anchors) |
| `section` mandatory on every `required_review` | Yes |
| Evidence names matched path/symbol **and** rule | Yes |
| Ordering deterministic | Yes (contract, numeric section, type, match) |
| Monorepo / repo correct | Yes (`frontend/...` ≠ `sibling/...`) |

Fixture scenario:

```text
frontend/src/views/SalesReportView.vue
        ↓ explicit path
FE-UI-SHELL-001 §4 / §11 / §15
        ↓
required_review

frontend/src/views/UnrelatedView.vue
        ↓
no bindings

sibling/src/views/SalesReportView.vue
        ↓
no bindings  (same filename, wrong repo)
```

## Contract scope (sidecar)

Declare governance in `*.bindings.yml` next to contracts (discovered under
manifest `docs.contracts`, same roots as obligations):

```yaml
id: FE-UI-SHELL-001
trust_level: confirmed
repo: frontend

scope:
  paths:
    - frontend/src/views/**

sections:
  "4":
    title: Behavior — shared grid shell
    applies_to:
      paths:
        - frontend/src/views/SalesReportView.vue
  "11":
    title: Behavior — filters and dialogs
    applies_to:
      paths:
        - frontend/src/views/SalesReportView.vue
      symbols:
        - SalesReportView
  "15":
    title: Behavior — readability / done criteria
    applies_to:
      paths:
        - frontend/src/views/SalesReportView.vue
```

Section IDs are stable strings (`"4"`, `"11"`, `"15"`), not free-text headings alone.
**v0 emits bindings only from section `applies_to`** (contract-level `scope` is
declarative context; it does not alone produce `required_review`).

## Central API: `resolve_change_bindings`

```text
paths_changed[], symbols_changed[]
        │
        ▼
resolve_change_bindings(registry, …)   # pure
compute_change_bindings(workspace, …)  # load sidecars + IndexPolicy
        │
        ▼
bindings[]  (deterministic, ordered, IndexPolicy-scoped)
```

Package: `contractmesh.engine.change_bindings`.

### Input

```json
{
  "paths_changed": ["frontend/src/views/SalesReportView.vue"],
  "symbols_changed": ["SalesReportView", "SalesReportView.render"]
}
```

`Class.method` inputs also expand to the class (`SalesReportView`) so preflight-style
symbols match sidecars that declare the type. Git/`pr_impact` pass filename-derived
symbols (including `.vue`) into the same engine.

### Output

```json
{
  "version": "v0",
  "paths_changed": ["frontend/src/views/SalesReportView.vue"],
  "symbols_changed": ["SalesReportView"],
  "bindings": [
    {
      "contract_id": "FE-UI-SHELL-001",
      "section": "4",
      "confidence": "high",
      "binding_type": "explicit_path",
      "action": "required_review",
      "repo": "frontend",
      "evidence": {
        "path": "frontend/src/views/SalesReportView.vue",
        "rule": "frontend/src/views/SalesReportView.vue",
        "trust_level": "confirmed"
      }
    }
  ]
}
```

### Action levels

| Action | Meaning | Source |
| --- | --- | --- |
| `required_review` | Must review this section before concluding the change | **v0:** `explicit_path` / `symbol` only |
| `recommended_review` | Strong hint; agent should surface it | **Layer 2:** structural (after v0 precision is measured) |
| `possible_impact` | Soft / legacy signal | Semantic fallback, unresolved anchors without path/symbol proof |

Only `required_review` may come from deterministic **explicit** evidence in the
thin slice. Unresolved anchors alone stay at `possible_impact` — they must not
elevate to “obrigatório revisar”. The v0 engine never emits `possible_impact`.

## Target agent-facing output

Instead of:

```text
3 anchors unresolved; maybe docs impacted
```

prefer:

```text
High-confidence documentation impact

FE-UI-SHELL-001 §4
Reason: frontend/src/views/SalesReportView.vue matches explicit scope
Action: review required

FE-UI-SHELL-001 §11
Reason: SalesReportView symbol touched
Action: review required
```

## Shared binding graph (one engine, many consumers)

```text
resolve_change_bindings(...)
        │
        ├── preflight_change      → “read §4 before editing”   (next)
        ├── documentation_impact  → “revise §4 before concluding” (next)
        ├── completion_check      → “obligation linked to §4?”
        └── reanchor_check        → “scope left §4’s declared paths?” (later)
```

Do **not** build a second mapping motor only for `documentation_impact`.
Obligations’ `applies_when.paths` should eventually align with the same path
rules used in contract `scope` / section `applies_to`.

## Relationship to today’s `documentation_impact`

Current model (`none` / `possible` / `confirmed`) mixes:

- linked symbol/route/path changes;
- unresolved anchors (often elevating noise);
- known gaps;
- semantic mismatch.

Planned evolution:

1. `resolve_change_bindings` is the primary path/symbol mapper (**done for v0**).
2. `documentation_impact` **consumes** bindings (**done**):
   - `required_review` → `required_reviews[]` + `explicit_binding` reasons;
     confidence `high`, enforcement `soft_block` (without claiming confirmed inconsistency);
   - legacy linked-symbol / gap / test reasons still merge alongside;
   - `anchor_unresolved` is **not** promoted by this wiring.
3. Unresolved-anchor findings remain useful for **drift** / index health — not as
   the main “review this Behavior §” signal.

## Thin slice checklist

1. Schema: `*.bindings.yml` with `scope` + section `applies_to` — **done**
2. Pure engine: path + symbol only — **done**
3. Proof-bar fixture (SalesReportView / UnrelatedView / sibling) — **done**
4. Wire `documentation_impact` / preflight to prefer binding-driven `required_review` — **done**
5. **Measure** precision / noise reduction of explicit bindings in S4
6. **Then** layer 2: structural edges as `recommended_review` (separate metrics)

IndexPolicy applies: never bind or read paths the workspace policy denies.

## Non-goals (v0)

- Embedding-first matching for required review
- Structural fallback in the same release as explicit bindings
- “Smart” inference of which § applies without declared scope
- Auto-writing section bindings from prose
- Replacing contracts with a generic dependency graph product
- Shipping MCP-only binding APIs before measuring docs-impact noise in the wild

## Related docs

- [Obligations model](obligations-model.md) — verify before done; share path/symbol rules
- [Vue anchor coverage](vue-anchor-coverage.md) — closed before this axis
- [Re-anchor check](reanchor-check.md) — parked; may consume bindings later
- [Trust model](trust-model.md) — confirmed vs inferred
- [Roadmap](../ROADMAP.md)
