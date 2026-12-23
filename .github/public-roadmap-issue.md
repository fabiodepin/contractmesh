## ContractMesh public roadmap

Track progress against the [roadmap](../ROADMAP.md) and link completed work
to the [release notes](../RELEASE_NOTES.md). Checked items are available in
0.4.0. Open items describe product direction.

## 1. Adoption and onboarding

- [x] Install the CLI and MCP server from PyPI and [generate client settings](../docs/mcp-clients.md#generate-settings).
- [x] Initialize a workspace with an explicit index policy and optional [Git hooks and agent instructions](../docs/automation.md).
- [x] [Rank bootstrap evidence](../docs/bootstrap-with-ai.md#review-order) from code, tests and optional local Git history.
- [x] Preview cited Markdown drafts with the IDE agent and keep adoption under human review.
- [ ] Measure which drafts teams adopt and where the prompts need improvement.
- [ ] Suggest owners, ADRs and known gaps with supporting evidence.

## 2. Trust, provenance and preflight

- [x] Expose trust metadata and distinguish explicit knowledge, proposals and inferred links.
- [x] Support `orient_workspace` and preflight by symbol, path or contract ID.
- [x] Detect index file collisions and optionally reserve space for documented symbols.
- [ ] Show typed provenance consistently across MCP responses.
- [ ] Improve evidence for conflicts, known risks and ownership in preflight.
- [ ] Evaluate [reviewed examples and the lifecycle of known gaps](../docs/agent-ux-candidates.md).

## 3. Drift detection

- [x] Report unresolved anchors and contract mismatches through the optional drift index and `list_drift`.
- [ ] Reduce false positives and strengthen OpenAPI and client/server mismatch evidence.

## 4. Specifications and pull requests

- [x] Index [Spec Kit, Kiro and OpenSpec proposals](../docs/spec-driven.md) with `proposed` trust.
- [x] Validate references and flag potential conflicts with explicit limits and capacity constraints.
- [x] Check obligations, proposals and documented constants in [GitHub and Bitbucket PRs](../docs/pull-requests.md).
- [x] Suggest decisions to document after a merge using local Git evidence.
- [ ] Evaluate concise PR comments alongside existing logs and summaries.

## 5. Completion checks and document review

- [x] Evaluate [obligation sidecars](../docs/obligations-model.md) against changed paths with reproducible evidence.
- [x] Expose `completion_check` over MCP and distinguish zero applicable obligations from verified changes.
- [x] Index [nested Vue components and same-repository imports](../docs/vue-anchor-coverage.md).
- [x] Use [explicit path and symbol bindings](../docs/change-bindings.md) in preflight and documentation impact.
- [ ] Measure binding precision before expanding structural matching.
- [ ] Investigate broader structural checks and obligation coverage metrics.
- [ ] Measure how agents handle unresolved obligations before considering stronger enforcement.

## 6. Evolution and engineering memory

- [x] Keep optional Git mining and `evolution_trace` links at `inferred` trust.
- [ ] Enrich links between contracts, ADRs, tests and change history.

## Deferred work

External graph adapters, optional memory integrations, embedding-based recall
and [context freshness checks](../docs/reanchor-check.md) remain deferred.
Confirmed decisions take priority over inferred evidence. People decide
which drafts or proposals become contracts.
