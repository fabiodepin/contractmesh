# Re-anchor check (context freshness)

The index can be correct and the agent can still operate with **degraded
context**: long work sessions, scope creep, migration-heavy changes, or contracts
consulted once and never re-fetched.

This is a different problem from retrieval quality. ContractMesh may already
surface the right contract — but the agent is no longer anchored to it.

> **Ground before. Stay grounded. Verify before done.**

`reanchor_check` (planned) addresses the middle step. It does **not** replace
`preflight_change` or `completion_check`.

| Tool | Question |
| --- | --- |
| `preflight_change` | What is the risk **before** I edit? |
| `reanchor_check` | Has the current scope grown or drifted from relevant anchors? |
| `completion_check` | Did this change satisfy applicable **obligations**? |

Nothing here is shipped yet. Reopen implementation only after real sessions
(e.g. `app-vulnerabilities`) show agents start well-grounded and degrade during
long or wide changes.

## Why not “session health”

MCP servers typically **cannot** observe full chat history, token usage, or
session duration. Do not claim to measure “chat length” without client-provided
signals.

Prefer **re-anchoring** / **context freshness** based on **objective signals**
ContractMesh can actually observe or receive explicitly.

## Problem statement

> The problem is not only retrieving knowledge. It is ensuring the agent stays
> anchored to relevant knowledge after a long session or a wide change.

Good index + bad context = the colleague’s failure mode: knowledge exists, agent
operates on stale or incomplete grounding.

## Signal sources (v1)

| Source | Examples |
| --- | --- |
| **Workspace (objective)** | `paths_changed` count, repos touched, migration files, known-risk areas, contracts implied by paths |
| **Agent-reported (explicit)** | contracts already fetched this slice, preflight path set vs current paths, slice/step count |
| **Client (future)** | session metadata if Cursor/Claude expose it — not required for v1 |

Do **not** infer “long chat” without a signal. v1 uses workspace + agent input
only.

## Planned input (illustrative)

```json
{
  "paths_changed": [
    "server/src/routes/auth.ts",
    "server/src/services/AuthService.ts",
    "prisma/schema.prisma"
  ],
  "paths_touched_count": 17,
  "migration_files_touched": 4,
  "contracts_seen": ["AUTH-SESSION-001"],
  "preflight_paths": [
    "server/src/routes/auth.ts",
    "server/src/services/AuthService.ts"
  ]
}
```

`preflight_paths` vs current `paths_changed` enables a strong objective rule:

> The original grounding no longer covers the current scope.

Example: preflight on 4 paths, work expanded to 19 — recommend re-anchor before
continuing.

## Planned output (illustrative)

```json
{
  "status": "reanchor_recommended",
  "reanchor_recommended": true,
  "reasons": [
    "wide_change_surface",
    "migration_heavy_change",
    "confirmed_contract_not_refetched",
    "preflight_scope_stale"
  ],
  "actions": [
    {
      "type": "refetch_contract",
      "contract_id": "AUTH-SESSION-001"
    },
    {
      "type": "start_new_work_slice",
      "scope": [
        "server/src/routes/auth.ts",
        "server/src/services/AuthService.ts"
      ],
      "summary": "Finish auth flow changes before migration slice"
    },
    {
      "type": "run_completion_check",
      "paths_changed": ["server/src/routes/auth.ts"]
    }
  ],
  "card": {
    "text": "This change has expanded beyond the original scope. Re-anchor before continuing.\n\nSuggested slice:\n1. re-fetch AUTH-SESSION-001\n2. finish auth flow changes\n3. run completion_check\n4. start a new slice for database migration"
  }
}
```

### Status levels (no `blocked`)

| Status | Meaning |
| --- | --- |
| `healthy` | Scope and anchors appear consistent |
| `reanchor_recommended` | Soft suggestion to re-fetch contracts or narrow slice |
| `strong_reanchor_recommended` | Wide/migration-heavy or stale preflight scope |

No auto-block. No hidden auto-execution. Agent calls `reanchor_check` explicitly
when rules or heuristics suggest it — same pattern as `completion_check`.

## v1 heuristics (deterministic, tentative)

Thresholds `N` are workspace-configurable constants, not LLM judgment:

- more than `N` files in `paths_changed`
- more than `N` repos or architectural components touched
- migration files present (`prisma/migrations/**`, `db/changelog/**`, etc.)
- relevant contracts not in `contracts_seen` for this slice
- change touches paths linked to `known_risk` gaps
- `preflight_paths` is a strict subset of current scope (scope grew since grounding)

## Separation from other tools

| Concern | Tool |
| --- | --- |
| Obligation compliance | `completion_check` |
| Scope / anchor freshness | `reanchor_check` |
| Repository vs confirmed knowledge | `list_drift` / drift index |
| Risk before edit | `preflight_change` |

Do not merge obligation evaluation into re-anchor logic.

## Implementation gate

Ship only if observed in real agent sessions:

1. Agent calls `preflight_change` / `fetch_hits` early, then stops re-consulting
2. `paths_changed` grows without contract re-fetch
3. Migration-heavy slices mix unrelated concerns
4. Developer reports “index was fine, agent lost the plot”

Until then: document and park. Next improvement should come from **observed
failure**, not more upfront design.

## Agent rule (future, soft)

When `reanchor_recommended` is true, surface reasons and suggested slice before
continuing. Do not treat `healthy` as permission to skip `completion_check` at
the end.

Derive `paths_changed` from the working tree before calling `reanchor_check` or
`completion_check` when the agent does not have an explicit diff.

## Related docs

- [Obligations model](obligations-model.md) — verify before done
- [Spec-driven development](spec-driven.md) — grounding vs workflow
- [Roadmap](../ROADMAP.md) — parked until grounding loop is proven in the wild
