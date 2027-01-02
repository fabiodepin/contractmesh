# Roadmap

ContractMesh helps a team capture rules from existing code, review changes
against those rules and decide which behavior to preserve. The
[release notes](RELEASE_NOTES.md) record what changed in each version.
Plans below can change as teams use the tools.

## Available in 0.7.0

| When | What you can do |
| --- | --- |
| Trying the product | Run `uvx contractmesh demo` in a temporary catalog. |
| In your editor | [Preview agent hooks, a Spec Kit extension and a companion skill](docs/agent-integrations.md). |
| Setting up | [Install from PyPI](README.md#install), review the index policy and generate [MCP settings](docs/mcp-clients.md#generate-settings) for your IDE. |
| Starting without contracts | [Review ranked evidence](docs/bootstrap-with-ai.md#review-order) with your agent and preview cited drafts. |
| Before planning | [Find decisions from a task](docs/intent.md) and compare the plan with confirmed rules before editing. |
| Similar product names | [Declare compound names](docs/intent.md#keep-compound-names-together) so a partial name match does not trigger the wrong review. |
| Planning | [Check a proposal](docs/spec-driven.md#review-a-feature) against existing contracts, ADRs, gaps and tests. |
| Editing | Use `preflight_change` to find risks and `completion_check` to verify applicable obligations. |
| Reviewing a pull request | Run [contract checks](docs/pull-requests.md) against the destination branch in GitHub Actions or Bitbucket Pipelines. |
| After a merge | [Review promotion suggestions](docs/spec-driven.md#after-a-merge) and choose which decisions belong in the repository. |

## Near-term priorities

1. Learn which drafts teams adopt and which evidence helps them review a rule.
2. Show the source and trust level of evidence consistently across MCP responses.
3. Reduce false positives in drift reports, preflight and pull request reviews.
4. Measure how often explicit bindings identify the right document sections
   before expanding structural matching.

[Agent workflow ideas](docs/agent-ux-candidates.md) include reviewed examples,
tracking known gaps over time and concise PR comments. [Agent-assisted review](docs/pr-reviews.md)
includes optional PR comments and suggestions from previous reviews.
The CI examples keep publication of comments off by default.

## 1. Adoption and onboarding — improving (P0)

The first goal is a useful draft within about two minutes of setup. A human
decides which rules to adopt. Owner, ADR and known-gap suggestions remain
planned.

- `contractmesh bootstrap --suggest` finds assertions, field constraints,
  guards, numeric bounds and controller dependencies. Use `--dry-run` for JSON.
- `contractmesh bootstrap --agent` and `bootstrap_review` rank groups of
  related observations. Optional [local Git history](docs/bootstrap-with-ai.md#local-git-history)
  can reveal tests that changed alongside code.
- [IDE-assisted drafting](docs/bootstrap-with-ai.md#draft-one-contract)
  checks the snapshot and citations for each rule. MCP previews are read-only.
  The CLI saves drafts separately from adopted contracts.

Next, simplify the [first-run prompts](docs/bootstrap-with-ai.md#quick-prompt)
and collect examples of citations that needed correction.

## 2. Trust, provenance, and preflight — improving (P0)

`orient_workspace` introduces an unfamiliar project. `preflight_change`
accepts paths, symbols or contract IDs. A supplied ID tells the tool which
contract to retrieve. Reviewers decide whether it applies.

The [index policy](docs/manifest-reference.md#index-security-model) requires
an explicit mode. New projects use an allowlist. Optional structural edges
connect imports, routes, services and repositories. Investigate missing
context with `contractmesh index --explain PATH` or `explain_index_path`.

Retrieval ranks evidence using `source_type` and `trust_level`. Further work
includes exposing those fields across MCP responses and giving agents
clearer evidence of conflicts, known risks and ownership before editing.

## 3. Drift detection — improving (P1)

The optional drift index and `list_drift` surface unresolved anchors and
mismatches between contracts and implementation. Improve the classification
of these findings and the evidence for OpenAPI and client/server mismatches.

## 4. Spec-driven development and PR review — available

Enable [Spec Kit, Kiro and OpenSpec](docs/spec-driven.md) per workspace.
Requirements, acceptance criteria and references retain source locations
and `proposed` trust. `validate_change_spec` and `contractmesh spec validate`
resolve references and run preflight. Comparisons cover explicit minimums,
maximums and per-item capacity constraints.

[Pull request checks](docs/pull-requests.md) also compare changed integer
constants with named limits on the destination branch. Teams can choose
whether potential conflicts block a merge. General semantic comparison
remains open.

After integration, `suggest_spec_promotions` and `contractmesh spec suggest-promotions`
use Git revisions to suggest decisions for human review. Only the team can
adopt a proposal as durable knowledge.

## 5. Contract obligations and completion verification — improving (P1)

[Obligations](docs/obligations-model.md) define structural checks for
specific changes. `completion_check` evaluates changed paths against the
workspace policy and obligation sidecars. The result includes evidence,
the number of applicable obligations and a separate verification status.
A result with zero applicable obligations leaves the change unverified.

The PR command runs the same checks on committed files. A failed blocking
obligation stops the job. Unresolved checks request review.

Future work includes additional structural checks, coverage metrics and
measuring how consistently agents surface unresolved obligations.

## 5a. Vue and frontend anchors — available

[Vue coverage](docs/vue-anchor-coverage.md) includes nested views and
components, configured anchor limits and imports in `<script setup>`.
The optional structural graph resolves imports within the same repository.
The index policy still applies.

## 5b. Change-to-contract bindings — available

[Explicit bindings](docs/change-bindings.md) map paths and symbols to contract
sections. `documentation_impact` and preflight share this logic. For example,
a change to `SalesReportView.vue` can require review of specific sections of
`FE-UI-SHELL-001`. Unresolved anchors alone cannot trigger a required review.

Measure the precision of these matches before adding structural bindings.
Track structural and explicit results separately.

## 6. Evolution and engineering memory — improving

Optional Git mining and `evolution_trace` link changes to indexed evidence.
Git links remain `inferred`. Future work includes tracing a change across
contracts, ADRs, tests and revision history.

## Principles and scope

**Facts first. Inference second.** Reviewers should be able to trace a
claim to its source and see whether a human confirmed it. Graphs and
history provide evidence. Only people can adopt rules.

ContractMesh works alongside tests, documentation and specification tools.
The scope excludes a hosted service, autonomous coding agent, generic search
engine, vector database, universal parser and official Spec Kit extension.

## Deferred work

- Consider embedding-based suggestions if confirmed knowledge leaves gaps
  in retrieval.
- Revisit external graph and session memory integrations when teams can show a
  concrete need. The [adapter API](docs/adapter-api.md) includes a no-op adapter.
- Reconsider [context freshness checks](docs/reanchor-check.md) if agents lose
  relevant context as the scope of a task grows.
