# Roadmap

ContractMesh evolves across the lifecycle of engineering knowledge:

**Install → Adopt → Understand → Validate → Evolve**

This roadmap describes product direction, not a promise that themes map
one-to-one to release numbers. For shipped changes, see
[RELEASE_NOTES.md](RELEASE_NOTES.md).

Status labels:

- **Available** — implemented in the current `v0.1.x` line.
- **Improving** — usable today, with planned hardening or broader coverage.
- **Planned** — not yet part of the supported public surface.
- **Parked** — intentional deferral; reopen only when the grounding loop is proven.

## Near-term sequence

Force the loop that proves the thesis before expanding surface area:

```text
1. Cold start → drafts humans actually promote
2. Typed provenance visible on every MCP response
3. Stronger preflight / decision cards (conflict with confirmed knowledge)
4. Actionable drift (low noise)
5. Thin Spec-driven grounding: proposed ingest + validate_change_spec
6. Contract obligations + completion_check — use in the wild (real S4 obligations)
7. Vue / frontend anchor coverage (views/** + components/**) — **available** (thin slice)
8. Change-to-contract bindings — **available**; measure S4 docs-impact noise; structural layer 2 later
9. Only then: promotion suggestions, richer evolution, demand-driven adapters
```

**Near-term priority (observed S4 feedback):**

1. Configure real obligations; prove `completion_check` on `frontend/src/views/**` — **use**
2. Zero-obligation transparency (`verification: no_applicable_obligations`) — **available** (validate in wild)
3. Improve Vue collectors/anchors — [docs/vue-anchor-coverage.md](docs/vue-anchor-coverage.md) — **closed**
4. [Change bindings](docs/change-bindings.md) — **available** (engine + `documentation_impact`); measure S4 noise next; structural = layer 2

Keep `reanchor_check` parked.

**Agent UX backlog (ordered):** see
[docs/agent-ux-candidates.md](docs/agent-ux-candidates.md) —

1. Preflight by `paths` / `contract_id` — **available**
2. Canonical examples (good/anti pairs; human-confirmed)
3. Operational gaps with lifecycle + provenance
4. Short PR comment loop — **after** change bindings only

**Strategic differentiator:** typed trust, provenance, and source-neutral retrieval
across heterogeneous engineering knowledge.

**Strongest proof in the wild:** contracts and decisions that diverge from
implementation (drift) — and proposed changes that conflict with confirmed
knowledge (grounding).

## Foundation — available

- `pipx install "contractmesh[mcp]"` and `contractmesh init --here`
- Index and generated artifacts under `.contractmesh/`
- MCP tools, code anchors, crosslinks, preflight cards
- `contractmesh bootstrap --suggest` (drafts with source evidence)
- `tests/fixtures/basic-workspace/` regression fixture (`example-app`)
- `contractmesh check --release` maintainer gate
- **Index security:** explicit allowlist by default for new workspaces;
  `index.mode` required; denylist only when deliberately configured;
  `.contractmeshignore` + engine defaults (see
  [manifest reference](docs/manifest-reference.md))

## 1. Adoption and onboarding — improving (P0)

The biggest adoption barrier today is not navigation — it is the fear of writing
a lot of markdown up front. Without promoted contracts, ADRs, and gaps, Spec Kit
and similar workflows “win by default”: the user writes the change and proceeds.

**Goal:** in about two minutes, a new workspace should have useful drafts that a
human is willing to promote:

- contract drafts
- owner drafts
- ADR drafts
- known-gap drafts

- **Available:** `contractmesh bootstrap --suggest` finds assertions, field
  constraints, guards, numeric bounds and controller dependencies. Each
  draft links to files, symbols and lines. `--dry-run` previews the JSON.
- **Available:** ranked groups and a compact handoff to the current coding
  agent through `contractmesh bootstrap --agent` or `bootstrap_review` over MCP.
- **Available:** opt-in [Git signals](docs/bootstrap-with-ai.md#local-git-history)
  for recurring changes and tests that evolve with a source file.
- **Available:** [IDE-assisted contract drafts](docs/bootstrap-with-ai.md#draft-one-contract)
  with snapshot checks, per-rule citations and read-only MCP previews.
- **Available:** guided onboarding in `docs/bootstrap-with-ai.md` and
  `docs/dev-local.md`.
- **Planned:** owner, ADR and known-gap suggestions with supporting evidence.
- **Improving:** shorter, more guided first-run workflows and prompts.

**Rules:**

- Bootstrap suggestions must always be emitted as draft artifacts.
- Inferred knowledge must never be promoted automatically to confirmed contracts.

## 2. Trust, provenance, and preflight — improving (P0)

- **Available:** trust metadata and ranking (`source_type`, `trust_level`).
- **Available:** optional structural edges for imports, routes, services, and
  repositories.
- **Available:** `orient_workspace` MCP tool for concise workspace orientation.
- **Available:** adapter schema and built-in no-op adapter.
- **Available:** allowlist-first indexing (`index.mode` required; templates use
  allowlist); denylist only when deliberately configured;
  `.contractmeshignore` remains an additional layer;
  `contractmesh index --explain` / MCP `explain_index_path`.
- **Available:** `preflight_change` and related retrieval against existing
  knowledge.
- **Improving:** typed provenance across every MCP response.
- **Available:** `preflight_change` accepts `symbol` / `symbols`, `paths`, and
  `contract_ids` (at least one required; IndexPolicy on paths; explicit
  `contract_ids` are strong caller intent). See
  [docs/agent-ux-candidates.md](docs/agent-ux-candidates.md).
- **Improving:** broader preflight and decision-card evidence — surface conflicts
  with confirmed contracts, accepted ADRs, known risks, and ownership before an
  agent writes code (today’s grounding surface; does not wait on Spec-driven
  ingest).

Deep call graphs, universal Tree-sitter parsing, and broad semantic analysis
remain outside the core product scope.

## 3. Drift detection — improving (P1)

Best real-world *proof* of the trust thesis: contracts and decisions that diverge
from implementation. Priority is findings a human or agent will act on — not long
noisy lists.

- **Available:** optional drift index and `list_drift` MCP tool.
- **Available:** unresolved-anchor and contract-versus-code findings.
- **Improving:** lower-noise mismatch classification and stronger validation.
- **Improving (when OpenAPI is on a real happy path):** OpenAPI and
  client/server mismatch evidence.

## 4. Spec-driven grounding — ingestion and preflight available

Spec-driven tools (Spec Kit, Kiro, OpenSpec, and similar) drive a change through
specification, planning, and implementation. They may encode constitutions,
living specs, and organizational presets. ContractMesh complements them as an
independent knowledge layer — not a replacement for their workflow.

The source checkout supports opt-in ingestion for Spec Kit, Kiro and OpenSpec.
Artifacts carry `proposed` trust, provider and feature scope. Requirements,
acceptance criteria and explicit references retain source line numbers.
`validate_change_spec` and `contractmesh spec validate PATH` resolve the
feature's citations and run preflight on indexed targets. Reviewers can
inspect contracts, ADRs, registered gaps, owners and suggested tests.
Quantitative checks flag potential conflicts with explicit minimums, maximums
and per-item capacity constraints. [Pull request checks](docs/pull-requests.md)
also compare changed integer constants with named limits on the destination
branch. General semantic comparison remains open.

After integration, `suggest_spec_promotions` and `contractmesh spec suggest-promotions`
compare local Git revisions and suggest durable outcomes for human review.
Unresolved conflicts call for reconciliation before promotion.

A proposed spec is never authoritative until a human promotes durable knowledge.

Do **not** promise an official Spec Kit extension, bundle, or workflow phase until
one exists. Competing on authorship of `spec.md` / plan / tasks is out of scope.

See [docs/spec-driven.md](docs/spec-driven.md).

## 5. Contract obligations and completion verification — planned (P1)

Close the agent governance loop: today ContractMesh grounds **before** edits
(`preflight_change`); the next step verifies **before** an agent declares a
change complete.

> **Ground before. Verify before done.**

**Concepts (see [docs/obligations-model.md](docs/obligations-model.md)):**

- **Contract** — durable knowledge (unchanged role)
- **Obligation** — verifiable rule derived from a contract (`{contract_id}.{slug}`)
- **Evidence** — structural proof of `passed`, `failed`, or `unresolved`

**Agent lifecycle trilogy:**

```text
preflight_change → implement → completion_check → drift / documentation impact
```

`completion_check` compares the **change** to applicable obligations.
`list_drift` compares **repository state** to confirmed knowledge. Do not merge
them.

**Planned (thin slice — v0):**

- Four invariants: block only when structural; unresolved ≠ passed; derived
  `agent_policy` only; reproducible evidence
- Engine: `resolve_applicable_obligations` + `evaluate_obligation` (separate steps)
- Fixture: `FE-UI-SHELL-001.use-shared-shell` (`reference` check, `severity: warn`)
- **`completion_check` MCP** — `paths_changed[]` input; thin wrapper over engine
- Deterministic engine tests + MCP/engine parity tests

**After v0:**

- Additional structural check types; `severity: block` where invariant 1 holds
- Diff-to-paths adapter (feeds same engine)
- Agent rule integration; PR/CI sinks
- Obligation coverage metrics in `status` / `index_status`

**Non-goals:** generic policy engine, prompt-only checklist, subjective
`block` rules, LLM-judged compliance.

## 5a. Vue / frontend anchor coverage — available (P1 thin slice, before change-bindings)

Observed gap: curated Vue globs missed nested views and typical
`src/components/**` trees, so related anchors and structural checks under-served
frontend monorepos.

**Design:** [docs/vue-anchor-coverage.md](docs/vue-anchor-coverage.md)

**Shipped thin slice:**

- Curation: `src/views/**/*.vue`, `src/components/**/*.vue` (+ system/global), PascalCase anchors
- Cap-aware; IndexPolicy still gates
- `structural_graph`: `<script setup>` import edges with resolved same-repo paths
- Proof bar: `EmailAuditView` → `S4DataGrid` / `S4Dialog` / `S4FiltersPanel`

Explicitly out: template parser, tag-without-import inference, semantic matching,
aggressive cross-repo heuristics.

Do this **before** change-bindings so §-level mapping has credible anchors.

## 5b. Change-to-contract bindings — available (engine + documentation_impact)

Sharpen diff → confirmed knowledge so agents get:

> `SalesReportView.vue` changed → **required review** `FE-UI-SHELL-001` §4 / §11 / §15

instead of noisy “unresolved anchors / maybe related docs.”

**Design:** [docs/change-bindings.md](docs/change-bindings.md)

**Shipped:**

- Engine v0: `resolve_change_bindings` / `compute_change_bindings` + `*.bindings.yml`
- `documentation_impact` / preflight / git wrapper **consume** the engine (no second matcher)
- Payload: `required_reviews[]` + `explicit_binding` reasons; high confidence; soft_block
- Proof bar: SalesReportView → §4/§11/§15; UnrelatedView / sibling → none
- `anchor_unresolved` is not promoted by this wiring

**Next:**

- Measure how much docs-impact noise drops on S4 with real `*.bindings.yml`
- **Then** layer 2: structural → separate metrics (avoid masking FP)

Unresolved anchors alone must not elevate to required review.

## 6. Evolution and engineering memory — improving (after grounding)

Useful memory layer; does not close the thesis alone. Enrich after provenance,
preflight, drift noise control, and the Spec-driven thin slice are credible.

- **Available:** optional git mining and evolution links.
- **Available:** `evolution_trace` MCP tool; git evidence remains `inferred`.
- **Improving (later in sequence):** richer contract ↔ ADR ↔ test ↔ change
  history.

## Philosophy

**Facts first. Inference second.**

Confirmed engineering knowledge before inferred repository evidence.

Contracts, ADRs and known gaps are explicit engineering knowledge.

Graphs, mining and embeddings are evidence.

Agents should know the difference — and the provenance of each source.

## Parked — reopen only after the grounding loop

These items stay intentionally deferred so they do not dilute trust/provenance
focus:

- Embeddings recall (`trust_level: suggestion`) — reopen only for recall that
  confirmed retrieval cannot cover; never as the primary product story
- Session memory via optional adapters — agent-memory territory; weak trust
  differentiator
- **Structural adapters** for external graph providers — schema/no-op is enough
  until real demand
- **codebase-memory-mcp** / **fog-context** integrations — premature until the
  core grounding demo is inevitable without them
- **`reanchor_check` (context freshness)** — suggest re-fetch contracts and new
  work slices when scope grows or anchors go stale; reopen only after real
  sessions show context degradation despite a good index. See
  [docs/reanchor-check.md](docs/reanchor-check.md). Not “session health” — MCP
  cannot observe full chat state without explicit/client signals.

## Non-goals

ContractMesh does not aim to become:

- a generic code search engine
- a vector database
- a hosted SaaS platform
- an autonomous coding agent
- a replacement for tests or documentation
- a Spec Kit / SDD workflow replacement (Spec Kit, Kiro, and similar remain complementary)
- a competitor in authoring specs, plans, or tasks
- an official Spec Kit extension in the near term (possible later; not promised)

These boundaries protect the trust model: explicit knowledge first, inferred
evidence second, human confirmation always.
