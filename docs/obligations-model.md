# Contract obligations and completion verification

Before editing, include the files you expect to touch in
`preflight_change(paths=["src/pages/UserPage.tsx"])` or run
`contractmesh intent --path src/pages/UserPage.tsx`. The file can be new.
For the example below, the agent learns that the page needs a reference to
`src/components/AppShell.tsx` while it can still adjust the plan.

The card summarizes the rules. Each entry in `details.obligations` includes
the source file, contract ID, revision, matching paths, severity, evidence
mode and required references. If the task starts without paths, repeat
preflight when you know them. Only explicit path matches trigger this preview.

After implementation, call `completion_check` with the changed paths. It
uses the same scope matcher and evaluates the available evidence.

[Pull request checks](pull-requests.md) run the same engine on committed
files and use the destination branch's obligations. The MCP tool evaluates
the current workspace.

## Why obligations, not “policy engine”

Not every contract section should become executable policy. ContractMesh preserves
three distinct concepts:

| Concept | Role | Example |
| --- | --- | --- |
| **Contract** | Durable engineering knowledge | `FE-UI-SHELL-001` — pages use shared shell |
| **Obligation** | Verifiable rule derived from a contract | `use-shared-shell` when `src/pages/**` changes |
| **Evidence** | Concrete proof of compliance or failure | `UserPage.tsx` imports `AppShell.tsx` |

Contracts remain human-authored knowledge. Obligations are a **thin, optional**
executable layer on top — only where checks can be objective or honestly marked
`unresolved`.

ContractMesh must **not** become a generic CI framework or heavyweight policy
engine. Obligations are contract-scoped, evidence-backed, and severity-graded.

## Invariants (non-negotiable)

These rules apply to every version of the obligations engine. Implementers must
not relax them for convenience.

1. **Block only when structural and deterministic.** An obligation may set
   `severity: block` only when `evidence_mode: structural` and the `check.type`
   is objectively evaluable from repository facts (imports, paths, symbols,
   routes). Semantic or human obligations must never produce `can_mark_done:
   false`.

2. **`unresolved` never becomes `passed`.** There is no fallback, downgrade, or
   “best effort” promotion. If the engine cannot prove compliance, status stays
   `unresolved` or `failed` — never `passed`.

3. **`agent_policy` is always derived, never input.** Callers (agents, MCP clients,
   CI) supply change facts (`paths_changed`, etc.). They must not send
   `can_mark_done`, checklist state, or policy overrides. The engine computes
   `agent_policy` exclusively from obligation results.

4. **Evidence must be reproducible.** Every `passed`, `failed`, or `unresolved`
   outcome must carry enough provenance to replay the decision: obligation
   `id` + `revision`, check type, matched paths, collector method, and
   `trust_level`. A human or test must be able to verify the verdict without
   trusting agent narration.

## Agent lifecycle trilogy

Three tools answer three different questions at three moments:

```text
preflight_change     →  What is the risk before I edit?
        ↓
    implement
        ↓
completion_check     →  Did this change satisfy applicable obligations?
        ↓
drift_check / documentation_impact
                     →  Does the system still match confirmed knowledge?
```

| Tool | Compares | When |
| --- | --- | --- |
| `preflight_change` | Symbol / diff vs confirmed knowledge, gaps, tests | Before editing |
| `completion_check` | Change vs applicable obligations | Before marking done |
| `list_drift` / drift index | Repository state vs confirmed contracts | Ongoing / post-change review |

Do not merge these concerns. Drift is “system vs knowledge.” Completion is
“change vs verifiable obligations.” Documentation impact should eventually
consume the same [change bindings](change-bindings.md) as preflight and
obligations — not a parallel soft matcher.

## Obligation identity and versioning

Use **globally stable IDs** for logs, evidence, PR comments, and evolution:

```text
{contract_id}.{obligation_slug}
```

Example: `FE-UI-SHELL-001.use-shared-shell`

When obligations are declared **inside** the contract document or a contract
sidecar, `contract_id` is implicit from context — do not duplicate it in every
obligation block.

When obligations live in a **registry** or cross-contract sidecar, include
`contract_id` explicitly:

```yaml
id: FE-UI-SHELL-001.use-shared-shell
contract_id: FE-UI-SHELL-001
revision: 1
```

**`revision`** is required early. Obligations can evolve without changing the
contract’s identity; evidence must record which revision was evaluated.

## Obligation schema

Place a sidecar such as `FE-UI-SHELL-001.obligations.yml` under a configured
contract root and include it in the indexing policy. The filename supplies
the contract ID.

```yaml
obligations:
  - id: use-shared-shell
    revision: 1
    summary: New pages must use the shared AppShell component.
    applies_when:
      paths:
        - "src/pages/**"
    check:
      type: reference
      requires:
        - src/components/AppShell.tsx
    severity: warn          # info | warn | block
    evidence_mode: structural
```

### `applies_when`

Deterministic scope only:

- `paths` — glob patterns against changed or touched files
- future: `symbols`, `repos`, `kinds` — when collectors support them reliably

No subjective triggers (“when UX changes”).

### Validate the configuration

Run `contractmesh check` after syncing. Each obligation needs an ID, a
nonempty `applies_when.paths` scope and a `check` with `type: reference`
and at least one path in `requires`. Use workspace-relative paths and the
block lists shown above. Defaults are revision 1, `warn` and `structural`.
Use distinct IDs and positive revisions. Reserve `block` for structural
evidence. Duplicate keys, invalid severity or evidence mode, unsupported
checks and empty lists are errors.

An invalid definition stops the workspace check and path preflight.
`completion_check` returns `registry_invalid`. A PR with invalid destination
rules exits with code 2. Fix the indicated sidecar and rerun the check.

### What a reference establishes

The current collector recognizes static JS/TS imports and re-exports,
including type-only and side-effect imports. It resolves relative paths
and the `@/` alias for `src/`. It ignores comments and example text in
strings. Dynamic imports are outside its scope. A reference can exist even
when a component is unused. Keep a rendering test for behavior such as
whether the user actually sees the shared shell.

### `severity`

| Level | Effect of a failed check |
| --- | --- |
| `info` | Surface in completion report; does not block done |
| `warn` | `requires_ack: true` — agent must not silently mark done |
| `block` | `can_mark_done: false` — only for deterministic, objective rules |

Start with `warn` as the default. Reserve `block` for rules like “every new
admin route must use `AdminShell`” — never for subjective UX consistency.

### `evidence_mode`

Explicit trust boundary for auto-evaluation:

| Mode | Engine behavior |
| --- | --- |
| `structural` | Auto-evaluate to `passed`, `failed`, or `unresolved` |
| `semantic` | May suggest; default `unresolved` — **never auto-PASS** (post-v1) |
| `human` | Always `unresolved` until a human confirms — **never auto-PASS** |

**Invariant:** `unresolved` never equals `passed`. Agents must not treat
uncertainty as compliance. This is a hard product rule, not a convention.

See [Invariants](#invariants-non-negotiable) above.

## Engine architecture

The obligations engine is a **pure function** over workspace state and change
facts. Two steps must remain separate:

```text
paths_changed[]
        │
        ▼
resolve_applicable_obligations(paths, obligation_registry)
        │  glob match on applies_when; no check evaluation yet
        ▼
evaluate_obligation(obligation, paths, workspace_collectors)
        │  one check type at a time; returns status + evidence
        ▼
aggregate_completion_result(evaluations)
        │  derives status, can_mark_done, requires_ack, agent_policy
        ▼
completion_check response
```

| Function | Responsibility |
| --- | --- |
| `resolve_applicable_obligations` | Given changed paths, return obligations whose `applies_when` matches |
| `evaluate_obligation` | Run one obligation’s `check` against applicable paths; emit evidence |
| `aggregate_completion_result` | Roll up per-obligation status into response-level policy |

Do not combine applicability and evaluation in one pass. Future check types
(`symbol_touched`, `test_exists`, multi-repo scope) depend on this split.

**First proof bar:** given the same `paths_changed` and workspace index, the
engine must always return the same obligations, statuses, and evidence. Only
after that determinism is proven should the MCP tool expose the engine.

## Thin slice (v0 — first implementation)

The first shipped slice is intentionally small: one contract, one obligation,
one check type, path-based input only.

### Fixture contract

**Contract:** `FE-UI-SHELL-001`

**Obligation:** `FE-UI-SHELL-001.use-shared-shell` (`revision: 1`)

```yaml
applies_when:
  paths:
    - src/pages/**

check:
  type: reference
  requires:
    - src/components/AppShell.tsx

severity: warn
evidence_mode: structural
```

(`contract_id` omitted — declared in contract sidecar context.)

### Input (v0)

`completion_check` accepts **only** resolved path lists:

- `paths_changed` — array of repo-relative paths touched by the change

Do **not** accept raw unified diff or branch ranges in v0. Callers that have a
diff must resolve it to paths first (e.g. via `pr_impact` or git) and pass
`paths_changed`. Diff parsing may be added later as a separate adapter that
still feeds the same engine.

No `symbol` narrowing in v0.

### Minimal output (v0)

```json
{
  "status": "warning",
  "can_mark_done": true,
  "requires_ack": true,
  "applicable_obligations": 1,
  "verification": "evaluated",
  "coverage": {
    "status": "assessed",
    "checked_paths": 1,
    "total_paths": 1,
    "paths": [
      {"path": "src/pages/UserPage.tsx", "checks": ["obligation"], "gaps": []}
    ]
  },
  "obligations": [
    {
      "id": "FE-UI-SHELL-001.use-shared-shell",
      "revision": 1,
      "status": "failed",
      "severity": "warn",
      "evidence_mode": "structural",
      "evidence": [
        {
          "type": "missing_reference",
          "path": "src/pages/UserPage.tsx",
          "expected": "src/components/AppShell.tsx",
          "collector": "import_scan",
          "trust_level": "implementation"
        }
      ]
    }
  ],
  "agent_policy": {
    "can_mark_done": true,
    "requires_ack": true
  }
}
```

Aggregate `status` values: `passed` | `warning` | `blocked`.

`verification` distinguishes empty coverage from real evaluation:

| `verification` | Meaning |
| --- | --- |
| `evaluated` | At least one applicable obligation was checked |
| `no_applicable_obligations` | `status` may still be `passed`, but nothing was verified |

Agents must not report “everything passed” when `verification` is
`no_applicable_obligations` — say that no applicable obligations were found.

In 0.5.0, `completion_check` reports
[coverage](pull-requests.md#read-the-coverage-report) separately from
`status` and `agent_policy`. Both passing and failing structural checks
count. An unresolved obligation records `unresolved_obligation` and its
ID. With no applicable obligations, `coverage.status` is `not_assessed`.
If a page passes its import check and a helper has no applicable check,
the obligations pass with `partial` coverage. A PR can also cover that
helper through a supported comparison against a documented limit.

| Aggregate `status` | Condition |
| --- | --- |
| `passed` | All applicable obligations `passed` (or none applicable) |
| `warning` | No `block` failure; at least one `warn` `failed` or `unresolved` |
| `blocked` | At least one `block` severity obligation `failed` |

With `severity: warn` only in v0, `can_mark_done` stays `true` but
`requires_ack` is `true` when any warn obligation `failed` or `unresolved`.

## IndexPolicy security boundary

Obligations govern agent behavior; they must obey the same read boundary as
indexing and retrieval.

| API | Policy |
| --- | --- |
| `load_workspace_state(workspace)` | Walks the workspace with `IndexPolicy` — reads **only** allowed paths |
| `WorkspaceState.from_directory()` | **Test-only** — bypasses policy; never use from MCP |
| `completion_check(..., policy=...)` | Rejects `paths_changed` not permitted by `IndexPolicy` before evaluation |

`completion_check` must never inspect a path the workspace policy denies. Denied
paths in `paths_changed` return a structured `path_not_allowed` error — not a
traceback and not a silent skip.

Implemented in `contractmesh/engine/obligations/workspace_state.py` and
`paths.py`.

**Invariant:** production code must never construct `WorkspaceState` from the
filesystem without an `IndexPolicy`. This applies to all current and future
obligation collectors.

## `completion_check` MCP tool

The MCP handler must be a **dumb transport** layer over the engine:

```text
paths_changed[]
  → validate_paths_allowed (IndexPolicy)
  → load obligation registry
  → load_workspace_state (IndexPolicy-scoped snapshot)
  → completion_check(paths, registry, workspace, policy)
  → serialize CompletionResult.as_dict()
```

The MCP layer must **not**:

- re-evaluate applicability with parallel logic;
- recalculate `agent_policy`;
- interpret `severity` in the handler;
- invent fallbacks or accept agent checklist input.

### Frozen tool contract (v0 MCP)

| Input / condition | Response |
| --- | --- |
| `paths_changed=[]` | `status=passed`, no obligations |
| invalid path (absolute, traversal, empty) | `{"error":"invalid_path",...}` |
| path outside IndexPolicy | `{"error":"path_not_allowed",...}` |
| invalid registry / sidecar | `{"error":"registry_invalid",...}` |
| workspace missing / bad config | `{"error":"workspace_not_found"}` or `configuration_error` |
| success | `CompletionResult` JSON (~1:1 with `as_dict()`) |

Success output is the engine result — no extra MCP-only fields in v0.

### Error shape (frozen)

```json
{
  "error": {
    "code": "path_not_allowed",
    "path": "secrets/credentials.env",
    "message": "Path is outside the workspace IndexPolicy."
  }
}
```

No traceback. Do not reveal blocked file contents or policy internals beyond the
path the caller supplied.

## `completion_check` MCP tool — post-v0 input

Future versions may add:

- diff resolution helpers (still feeding `paths_changed` internally)
- optional `symbol` narrowing
- branch ranges via shared machinery with `pr_impact`

v0 remains `paths_changed` only.

The engine resolves **applicable obligations** from `applies_when` against
`paths_changed`, then evaluates each obligation’s `check`.

### Output (structured — full example)

```json
{
  "status": "blocked",
  "can_mark_done": false,
  "requires_ack": true,
  "summary": "1 obligation failed (block), 1 unresolved (warn)",
  "obligations": [
    {
      "id": "FE-UI-SHELL-001.use-shared-shell",
      "contract_id": "FE-UI-SHELL-001",
      "revision": 1,
      "severity": "block",
      "status": "failed",
      "evidence_mode": "structural",
      "evidence": [
        {
          "type": "missing_reference",
          "path": "src/pages/AdminUsersPage.tsx",
          "expected": "src/components/AppShell.tsx",
          "trust_level": "implementation"
        }
      ]
    },
    {
      "id": "FE-UI-SHELL-001.route-via-admin-router",
      "contract_id": "FE-UI-SHELL-001",
      "revision": 1,
      "severity": "warn",
      "status": "unresolved",
      "evidence_mode": "structural",
      "reason": "cannot prove route registration from current collectors"
    }
  ],
  "agent_policy": {
    "can_mark_done": false,
    "requires_ack": true,
    "blocked_obligations": ["FE-UI-SHELL-001.use-shared-shell"],
    "unresolved_obligations": ["FE-UI-SHELL-001.route-via-admin-router"]
  }
}
```

### Status aggregation

See [Thin slice (v0)](#thin-slice-v0--first-implementation) for v0 rules. Full
surface adds `blocked` when `severity: block` obligations fail.

`can_mark_done` is `false` only when a `block` obligation `failed` (invariant 1).
`requires_ack` is `true` when any `warn` obligation is `failed` or `unresolved`.

Evidence entries carry `collector`, matched `path`, and `trust_level` so the
decision is reproducible (invariant 4). Structural checks use `trust_level:
implementation`; they never claim `confirmed`.

### Agent-facing checklist (derived, not self-reported)

The MCP response may include a compact `card.text` checklist for agents — but
**only** from computed results. Agents must not assert “checklist ok” without
calling `completion_check`.

Example:

```text
Contract FE-UI-SHELL-001

Applicable obligations:
✓ use-shared-shell (passed)
  evidence: UserPage.tsx imports AppShell (implementation)
! route-via-admin-router (unresolved)
  reason: cannot prove route registration from structural collectors
✗ admin-pages-use-admin-shell (failed)
  evidence: AdminUsersPage.tsx — missing AppShell reference
```

## Relationship to spec-driven development

| Layer | Question |
| --- | --- |
| Spec / plan | What should we build? |
| Contract | What must remain true? |
| Obligation | What must be **verifiable** before we call the change done? |

`validate_change_spec` retrieves evidence for a **proposed** change, reports
preflight risk and flags potential conflicts with documented limits.
A reviewer decides whether the behavior is compatible.
`completion_check` checks an **implemented** change against obligations.

See [spec-driven.md](spec-driven.md).

## Workspace-wide obligation coverage (future metric)

Workspaces should eventually report how much confirmed knowledge is executable:

```text
12 confirmed contracts
 7 contracts with executable obligations
18 obligations total
 14 structural
  2 semantic
  2 human
```

This helps teams see how much knowledge is verifiable vs narrative-only — and
prioritize which contracts deserve obligation sidecars.

## Implementation status

The engine resolves applicable obligations, evaluates structural references
and aggregates the results. Both `completion_check` and `contractmesh pr check`
use this engine. Failed blocking obligations stop the PR check. An unresolved
check requires review.

Additional check types, coverage metrics and hard enforcement in the IDE
remain future work.

### Permanent regression (constitution)

`engine_result == mcp_result` in `scripts/lib/test_mcp_completion_check.py` must
stay green on every release. The MCP must never accumulate business semantics.

### Explicitly out of v0 thin slice

- Raw diff / branch input on `completion_check`
- Hard Cursor block on `requires_ack` / `can_mark_done`
- MCP auto-execution on session end
- Semantic obligation evaluation
- Embedding-based or LLM-judged compliance
- Obligations inferred automatically from contract prose

### Explicitly out of v1 (post-thin-slice)

- `evidence_mode: semantic` auto-evaluation
- Obligation coverage metrics
- Diff/branch input adapters (unless they only resolve to `paths_changed`)

## Agent integration (soft enforcement)

ContractMesh does **not** auto-run `completion_check`. The agent must call the
tool explicitly before declaring a change complete. The MCP server must not infer
session end or trigger verification hooks implicitly.

### Cursor rule (v1 — soft)

Before declaring a code change complete, call `completion_check` with all changed
paths. If `requires_ack` is true, surface unresolved/failed obligations and
evidence explicitly. Never treat `unresolved` as `passed`.

Do not hard-block the final response on `requires_ack` yet. First validate that
agents: (1) call the tool consistently, (2) pass all relevant paths, (3) honor
`requires_ack`, and (4) do not rationalize failures away. Harden after that
behavior is observed.

See `.cursor/rules/workspace-knowledge.mdc`.

## Non-goals

Contract obligations are **not**:

- a replacement for tests or linters;
- a generic OPA/Rego-style policy framework;
- prompt-only enforcement (“remember to use AppShell”);
- auto-promotion of draft or proposed knowledge;
- a substitute for human review on `human` evidence mode.

## Related docs

- [Design principles](design-principles.md) — facts first, inference second
- [Trust model](trust-model.md) — provenance on evidence
- [Contracts-first design](contracts-first.md) — contracts as durable knowledge
- [Spec-driven development](spec-driven.md) — grounding vs verification
- [Roadmap](../ROADMAP.md) — sequencing relative to preflight and drift
