---
id: ADR-CM-001
title: Start with the decisions an agent needs before editing
status: accepted
owner:
  team: maintainers
  service: contractmesh
related_contracts:
  - CM-CONTRACT-001
---

# Start with the decisions an agent needs before editing

The project exists to prevent an agent from making a plausible change that
contradicts a decision the team already made. A review at merge time is useful
but leaves the cost of implementing the wrong plan.

Use the task to recover context before files are known. Recheck the proposed
plan and the actual result. Keep the CLI and local MCP usable without sending
the workspace to an external model. A reviewer still owns the decision.

See [the original design principles](../design-principles.md) and
[the product contract](../contracts/product.md).
