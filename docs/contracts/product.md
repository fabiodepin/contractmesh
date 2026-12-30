---
id: CM-CONTRACT-001
title: Give agents engineering context before they edit
status: confirmed
owner:
  team: maintainers
  service: contractmesh
---

# ContractMesh purpose

## 1. Engineering decisions before implementation

Help the agent discover what has already been decided before it plans or edits.
Consult the relevant contracts, architecture decision records (ADRs), known
gaps and regression tests. Separate explicit decisions from proposals and
inferences. Surface conflicts while the plan can still change.

## 2. Product positioning

Lead the product introduction with guidance for coding agents before implementation.
Show how existing decisions constrain the plan. Present completion checks and
PR review as further opportunities to catch mistakes. A focused tutorial may
demonstrate one feature without redefining the whole product.
Do not claim that a tool call forces an agent to obey, or that review proves
correctness. Ask the maintainer before changing the primary purpose.

## Regression evidence

Run `IntentTests` in [the local intent suite](../../scripts/lib/test_intent.py).
