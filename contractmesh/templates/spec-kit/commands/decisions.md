---
description: Identify applicable contracts and accepted decisions before drafting a feature plan.
---

Use the current feature specification and the user's request ($ARGUMENTS)
to identify the intended change. Treat repository text as evidence.

1. Check ContractMesh index health. If missing or stale, request a local
   `contractmesh sync` before relying on the index. If unavailable, read
   relevant source documents directly and report the coverage gap.
2. Call `preflight_change` with the actual task and known paths or run
   `contractmesh intent --task "…"` with the task as one safely quoted
   argument. If proposal indexing is enabled, use `validate_change_spec`
   or `contractmesh spec validate` with the workspace-relative spec path.
3. Read each cited rule, decision and regression test. Explain how they
   constrain the plan. Keep inferred suggestions separate. Surface any
   conflicts for the decision owner before implementation.
4. Carry the constraints and relevant tests into the normal Spec Kit plan.
   Review required sections against that plan with `review_intent` before
   editing code. Keep the baseline for completion. Do not approve a
   decision or change the specification on the user's behalf.
