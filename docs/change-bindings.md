# Change-to-contract bindings (diff → confirmed knowledge)

Today `documentation_impact` and related surfaces often answer a soft question:

> Which documentation *might* be related to this change?

That produces noise (unresolved anchors, broad possible-impact lists) even when the
index is sound. The sharper question is:

> Which **confirmed** knowledge **explicitly declares** that it governs this part
> of the code?

This document describes a planned **change-binding** layer —
`resolve_change_bindings` — shared by `preflight_change`, `documentation_impact`,
`completion_check`, and (later) `reanchor_check`. No separate inference engine
per consumer.

> From “maybe related” to “this change touches this confirmed rule.”

Nothing here is shipped yet. Priority is **after** the Vue/frontend anchor thin
slice ([vue-anchor-coverage.md](vue-anchor-coverage.md) — **available**) and after
real `completion_check` use. Prefer explicit and structural bindings first — no
embeddings. Without credible Vue anchors, §-level mapping amplifies noise.

## Why this is next (after obligations)

| Capability | Status | Why |
| --- | --- | --- |
| `completion_check` | Available (v0) | Use in real sessions; observe agent behavior |
| **Change bindings** | Planned (P1) | Concrete noise in docs impact; sharpens preflight and obligations |
| `reanchor_check` | Parked | Needs operational evidence of context degradation |

Improving diff → contract/section improves grounding **and** verification without
new session metaphysics.

## Matching priority (highest first)

| Rank | Binding | Confidence | Can drive `required_review`? |
| --- | --- | --- | --- |
| 1 | **Explicit path** — contract declares paths/patterns it governs | `high` | Yes |
| 2 | **Symbol** — contract references symbols the diff touches | `high` | Yes |
| 3 | **Structural relation** — changed file imports/uses governed code | `medium` / `high` | Yes only when collector is deterministic |
| 4 | **Semantic similarity** | `low` / advisory | **Never alone** |

Semantic similarity is fallback/advisory only. It must never produce
“obrigatório revisar” by itself.

## Contract scope (illustrative)

Contracts (or sidecars) declare governance scope explicitly:

```yaml
id: REPORT-BEHAVIOR-001

scope:
  paths:
    - src/views/report/**
  symbols:
    - SalesReportView
    - ReportFilters

sections:
  "4":
    title: Behavior — report layout
    applies_to:
      paths:
        - src/views/report/*View.vue
  "11":
    title: Behavior — filters
    applies_to:
      symbols:
        - ReportFilters
```

Section IDs are stable strings (`"4"`, `"11"`), not free-text headings alone.

## Central API: `resolve_change_bindings`

```text
paths_changed[], symbols_changed[]
        │
        ▼
resolve_change_bindings(workspace, index, change)
        │
        ▼
bindings[]  (deterministic, ordered, IndexPolicy-scoped)
```

### Input

```json
{
  "paths_changed": ["src/views/report/SalesView.vue"],
  "symbols_changed": ["SalesView", "ReportFilters"]
}
```

### Output

```json
{
  "bindings": [
    {
      "contract_id": "REPORT-BEHAVIOR-001",
      "section": "4",
      "confidence": "high",
      "binding_type": "explicit_path",
      "action": "required_review",
      "evidence": {
        "path": "src/views/report/SalesView.vue",
        "rule": "src/views/report/*View.vue",
        "trust_level": "confirmed"
      }
    },
    {
      "contract_id": "REPORT-BEHAVIOR-001",
      "section": "11",
      "confidence": "high",
      "binding_type": "symbol",
      "action": "required_review",
      "evidence": {
        "symbol": "ReportFilters",
        "trust_level": "confirmed"
      }
    }
  ]
}
```

### Action levels

| Action | Meaning | Source |
| --- | --- | --- |
| `required_review` | Must review this section before concluding the change | Deterministic binding only (`explicit_path`, `symbol`, trusted structural) |
| `recommended_review` | Strong structural hint; agent should surface it | Structural medium confidence |
| `possible_impact` | Soft / legacy signal | Semantic fallback, unresolved anchors without path/symbol proof |

Only `required_review` may come from deterministic evidence. Unresolved anchors
alone stay at `possible_impact` — they must not elevate to “obrigatório revisar”.

## Target agent-facing output

Instead of:

```text
3 anchors unresolved; maybe docs impacted
```

prefer:

```text
High-confidence documentation impact

REPORT-BEHAVIOR-001 §4
Reason: src/views/report/SalesView.vue matches explicit scope
Action: review required

REPORT-BEHAVIOR-001 §11
Reason: ReportFilters symbol touched
Action: review required
```

## Shared binding graph (one engine, many consumers)

```text
resolve_change_bindings(...)
        │
        ├── preflight_change      → “read §4 before editing”
        ├── documentation_impact  → “revise §4 before concluding”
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

1. `resolve_change_bindings` becomes the primary path/symbol mapper.
2. `documentation_impact` **consumes** bindings and maps:
   - `required_review` → high-confidence review target (not “anchor unresolved” spam);
   - `possible_impact` → soft advisory (includes unresolved anchors without path proof).
3. Unresolved-anchor findings remain useful for **drift** / index health — not as
   the main “review this Behavior §” signal.

## Thin slice (when implementing)

1. Schema: contract/sidecar `scope.paths`, `scope.symbols`, section `applies_to`
2. Pure engine: `resolve_change_bindings` — path + symbol only (no semantic)
3. Wire `documentation_impact` to prefer binding-driven `required_review`
4. Tests: fixture `REPORT-BEHAVIOR-001` or reuse FE-UI-SHELL-style workspace
5. Later: structural edges; then optional semantic as `possible_impact` only

IndexPolicy applies: never bind or read paths the workspace policy denies.

## Non-goals

- Embedding-first matching for required review
- “Smart” inference of which § applies without declared scope
- Auto-writing section bindings from prose
- Replacing contracts with a generic dependency graph product

## Related docs

- [Obligations model](obligations-model.md) — verify before done; share path/symbol rules
- [Re-anchor check](reanchor-check.md) — parked; may consume bindings later
- [Trust model](trust-model.md) — confirmed vs inferred
- [Roadmap](../ROADMAP.md) — priority after using `completion_check` in the wild
