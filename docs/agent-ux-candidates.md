# Agent UX candidates (preflight, examples, gaps, PR loop)

Four related ideas improve how agents and humans use ContractMesh. They are
**not** all next to implement. Priority and gates below.

> Use `completion_check` in real sessions first. Then pick the next item by
> observed friction — not by wishlist completeness.

## Priority

| Rank | Item | Why | Gate |
| --- | --- | --- | --- |
| 1 | **Preflight UX** (`paths` / `contract_id`) | Low risk; removes friction on a core tool already in use | **Available** (thin ergonomics fix) |
| 2 | **Canonical examples** | Agents learn better from good/bad pairs than long prose | Document now; implement after sessions confirm need |
| 3 | **Operational gaps** | Review/dev findings should survive into the next task | Document lifecycle; avoid infinite informal backlog |
| 4 | **Short PR human loop** | High value, low noise | **Depends on change bindings** — otherwise noisy comments |

Related parked/planned work: [change-bindings.md](change-bindings.md),
[reanchor-check.md](reanchor-check.md), [obligations-model.md](obligations-model.md).

---

## 1. Preflight UX — paths and contract IDs (available)

`preflight_change` accepts natural targets (thin ergonomics fix — not a new product axis):

```text
preflight_change(paths=["docs/contracts/FE-UI-SHELL-001.md"])
preflight_change(contract_ids=["FE-UI-SHELL-001"])
preflight_change(
  paths=["src/views/report/SalesView.vue"],
  symbols=["SalesReportView"]
)
```

Rules:

- At least one of `symbol` / `symbols`, `paths`, or `contract_ids` is required.
- `paths` are IndexPolicy-scoped (files may not be changed yet — prefer `paths` over `paths_changed`).
- `contract_ids` are **strong caller intent**: returned without proving relevance.
- `symbol` / `symbols` keep prior behavior.
- Combinations allowed; no new ranking/trust heuristics.

---

## 2. Canonical examples (versioned good / anti pairs)

Beyond contract prose: stable pointers to reference implementations and
explicit anti-examples. Agents often follow concrete pairs better than abstract
paragraphs.

```yaml
examples:
  canonical:
    - path: src/views/DhcpMonitoringView.vue
      revision: 3
      reason: "Reference implementation for split-panel monitoring views"
  anti_patterns:
    - path: src/views/LegacyAuditView.vue
      reason: "Avoid dense single-panel layout"
```

**Rules:**

- Examples are **explicit confirmed knowledge**, not “the model found something similar.”
- Anti-examples must be **human-confirmed**. Never let the agent classify a view
  as “bad” and persist that alone.
- Surface in preflight as evidence, e.g.  
  *“Governed by FE-UI-SHELL-001. Canonical reference: DhcpMonitoringView.vue.”*

Candidate after real sessions — not before completion_check / preflight UX need
is clearer.

---

## 3. Operational gaps (not only structural)

`FE-KG-*` style architectural gaps remain useful. Teams also need gaps found in
review or day-to-day work:

```text
UI-GAP-014
EmailAuditView still duplicates grid spacing CSS.
Avoid copying this pattern into new views.

DB-GAP-009
Migration 20260814_auth_cleanup is difficult to rollback safely.
Changes touching auth schema require manual review.
```

**Lifecycle (required):** `open` → `accepted` → `resolved` | `superseded`

**Provenance (required):** e.g. `source: human_review`, `introduced_by: PR-1842`

Gaps must not become an infinite informal backlog. Prefer few high-signal items
with clear status over many undated notes.

---

## 4. Short human loop on PRs (after change bindings)

Goal: one automatic PR line, not a 50-item report:

```text
ContractMesh: FE-UI-SHELL-001 §4/§11 touched · review shell usage · completion_check: warning
```

Natural sequence:

```text
change bindings
    → deterministic touched contracts/sections
    → tiny PR review summary
```

Do **not** ship this before [change bindings](change-bindings.md). Without
high-confidence “this diff touches FE-UI-SHELL-001”, comments become noise.

---

## What not to do now

- Do not implement #2–#4 before observing `completion_check` (and, for #4,
  shipping change bindings).
- Do not auto-promote agent-discovered anti-examples or gaps.
- Do not expand preflight into a second change-binding engine — when bindings
  land, preflight should consume them.

## Related docs

- [Change-to-contract bindings](change-bindings.md)
- [Obligations model](obligations-model.md)
- [Trust model](trust-model.md)
- [Roadmap](../ROADMAP.md)
