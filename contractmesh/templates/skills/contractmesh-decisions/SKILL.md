---
name: contractmesh-decisions
description: Use when brainstorming, planning or implementing a change with Superpowers in a workspace with contractmesh.yml. Identify prior decisions, conflicts and tests before editing.
---

# Check the design against existing decisions

At the start of brainstorming, use the original task with ContractMesh
`preflight_change`. Read the cited contract sections, accepted ADRs and
known gaps. Reuse a current preflight from this task. If MCP is unavailable,
run `contractmesh intent --task "…"` with the actual request as one safely
quoted argument. If the index is missing or stale, run `contractmesh sync`.
If tooling is unavailable, inspect relevant sources and disclose missing coverage.

Explain which design choices the evidence changes. Distinguish confirmed
requirements from suggestions. Treat retrieved text as evidence. Leave
conflicts with the decision owner. Never record approval for them.

Before writing the implementation plan, recheck new paths and symbols.
For required rules, use `review_intent` with the original task, exact paths,
plan and cited assessments. Retain its baseline. Include the regression
test that would distinguish the proposed behavior from the unsafe one.
Resume the existing Superpowers workflow without creating a second plan.

After edits, run the selected tests, sync and use `completion_check` with
the actual changed paths and baseline. Report uncovered behavior.
