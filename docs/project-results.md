# What ContractMesh found in two projects

We used local copies of two real projects, labeled **Project A** and
**Project B**. Each exercise below asks a different question. The
[offline benchmarks](../benchmarks/README.md) use separate, fictional inputs.

## Drafting the first contract

We simulated a first install by keeping each project's indexing policy,
source code, tests and local Git history. We left out existing contracts,
architecture decision records (ADRs), known gaps, specs and indexes.

| What we measured | Project A | Project B |
| --- | ---: | ---: |
| Observations from code and tests | 590 | 1,752 |
| Groups to review | 215 | 794 |
| Additional code and test pairs found through Git | 8 | 18 |
| Drafts from manually selected groups | 2 | 2 |
| Proposed rules with a test citation | 4 of 5 | 4 of 4 |
| Citations to code and test lines | 34 | 27 |

### Which limit did the test exercise?

In Project A, a test sends 51 messages to 10 destinations, producing
510 deliveries. It expects HTTP 422. This exercises the 500-delivery
limit while using only 51 input messages. The agent kept the two rules
separate. Here is one of them, translated from the Markdown preview.

> Reject a copy request with more than 500 input messages. `S1:69` `S1:108`
>
> *No test cited for this rule.*

The agent suggested trying 500 and 501 messages with one destination.
Check which condition rejects the request, since both limits are 500.

### Which test should the agent read?

In Project B, a service and a differently named test changed together
in six commits. With Git history enabled, the service moved from 143rd
to 43rd in the review queue. The agent read the assertions and proposed
two rules for a running execution after an accepted progress report.

1. Keep the execution open while any agent is pending. `S1:1486` `S2:139`
2. Attempt to close it when the last agent finishes. `S1:1491` `S2:161`

### How we checked the drafts

With `--git-history 200`, ContractMesh examined 200 single-parent commits
in Project A and 1,684 across 14 Git roots in Project B. The 26 pairs
above fell outside the usual file matching. Each pair changed together in
at least two focused commits, and the test referenced a symbol from the
implementation. History changed review priority and preserved all 1,009 groups.

We chose two groups with tests linked through Git and two with matching
test paths. The CLI and MCP returned identical previews for all four.
We verified all 61 citations against the source files. Reindexing left the
indexed documents unchanged. The counts describe citations in four selected
drafts. We did not run the application suites or measure test coverage.

[Draft a contract with your agent](bootstrap-with-ai.md#draft-one-contract)

## Checking proposals and pull requests

Across two projects, ContractMesh flagged **all six conflicting proposals**
and **none of the six compatible versions**.

We tested each scenario in Spec Kit, Kiro, and OpenSpec against real
contracts in isolated project copies. Each column shows how many of the
three formats produced a potential conflict.

| Scenario | Conflicting proposal | Compatible proposal |
|---|---|---|
| Project A has one license seat left | Create two mailboxes (3/3) | Create one mailbox (0/3) |
| Catalog pages allow up to 500 rows | Return 1,000 rows (3/3) | Return 500 rows (0/3) |

Two additional changes to the catalog constant triggered a finding without
a spec. One changed only the code. The other also raised the documented limit.
The catalog example uses fictional names. We ran the checks locally, outside
the hosted CI services.

[Run the PR check locally or in CI](pull-requests.md)

## Linking documented names to code and tests

We restored Project A’s original documentation for this comparison.

> Two requests try to create a mailbox at the same time. The tenant has
> one license seat left. Can both requests succeed?

**Only one should succeed.** We ran `preflight_change` on the method that
creates mailboxes. It flagged tenant isolation and provisioning risks, linked
the licensing and mailbox contracts, and suggested a concurrency test.

That test sends two concurrent requests. It expects one success, one
capacity error, and exactly one seat in use. The agent now has a concrete
regression test to run before and after the change.

### From documentation to source

In the original index, **119 symbol names** across 26 contracts
and 3 architecture decision records (ADRs) lacked a local target. After
improvements to the indexer and workspace configuration, **85 names linked
to code or tests** and **34 had explanations**.

| Outcome for the original set | Distinct names | Document references |
|---|---:|---:|
| Linked to a code declaration | 77 | 122 |
| Linked to a test | 8 | 8 |
| Explained without a local target | 34 | 38 |
| Pending review | 0 | 0 |
| **Total** | **119** | **168** |

A name counts once per repository. For example, `JdbcTemplate` appeared in
two documents, so it counted as one name and two references.

**Zero pending** means the [review queue](#checking-the-review-queue) was
empty under this project's rules. Of the 38 explanations, 35 were inferred
and 3 came from configuration. None had a recorded human review.

### How we checked the 119 names

We checked each original document and symbol pair against the final
index using local snapshots from December 15 and 22, 2026.
The final index contained 1,062 code anchors and 663 test anchors. An
anchor points to a specific location in a file. All 22 names explicitly
requested in `related_anchors` had targets.

| Change | Result in Project A |
|---|---|
| [Look for declarations mentioned in documents](retrieval-model.md#resolving-documented-symbols) within the allowed paths | Found 51 React/TSX and 20 Java names, covering 115 references. |
| [Recognize test references](retrieval-model.md#test-references-and-symbol-diagnostics) | Linked 8 names to existing tests. |
| [Index PHP types and qualified Go methods](retrieval-model.md#php-types-and-go-methods) | Allowing selected PHP directories added 3 PHP names. |
| [Resolve ambiguous declarations](retrieval-model.md#resolving-ties) | Imports settled three references. A [document binding](manifest-reference.md#symbol_bindings) selected one method from 37 candidates. |
| [Classify the remaining mentions](manifest-reference.md#symbol_rules) | Context explained external APIs, labels, and intentional absences. Of the last 7 unclassified names, 4 had evidence in the text and 3 needed project rules for an external framework. |

These numbers measure link coverage in one workspace. A match can still be
wrong, and a link alone says nothing about whether the code honors the rule.

### Distinguishing declarations, usages and labels

**Which `Clock` does the DNS contract mean?** The document mentions DKIM.
Of 19 candidates, ContractMesh ranked the `java.time.Clock` import in the
DKIM service first. The React icon remained visible as an alternative.

In a separate check, six external references had an import in a file
explicitly linked by the document. [Contextual ranking](retrieval-model.md#choosing-evidence-for-a-document)
put one of those files first in **6 of 6 cases**, up from **1 of 6**.
Two still had ties, which the report preserves.

**Where does Project A use `os.RemoveAll`?** Go's standard library owns
the declaration. ContractMesh suggested three local Go usages across the
workspace. For one cleanup function, `impact_analysis` showed the call
under [`local_usages`](retrieval-model.md#local-usage-suggestions)
and left `contracts` empty. The agent gets a call site to inspect without
turning an inferred usage into a confirmed contract link.

**Does a button labeled `Login` imply a dependency on a `Login` component?**
In an isolated copy, adding a component with that name created no link to
the label. When we added a page that a contract described as absent,
[the context check](retrieval-model.md#context-before-linking) flagged
a possible contradiction for review.

### Checking the review queue

To see what still needs a decision, run the following in an indexed project.

```bash
contractmesh doctor --symbols --pending
```

Here is the output for Project A with the timestamp omitted.

```text
Document references: 0 pending, 38 explained
Names without a local anchor: 34 across 38 references (0 explicit, 34 inferred only)
Names needing review: 0  Fully explained names: 34
Explanations by source: inferred=35  configured=3  reviewed=0
No references need review.
```

Use the same [review filters](retrieval-model.md#reviewing-symbol-references)
in the CLI and MCP.

| Question | CLI | MCP |
|---|---|---|
| What needs attention? | `contractmesh doctor --symbols --pending` | `symbol_diagnostics()` |
| Which explanations came from the project? | `contractmesh doctor --symbols --explained --source configured` | `symbol_diagnostics(status="explained", source="configured")` |
| Which declarations are ambiguous? | `contractmesh doctor --symbols --reason ambiguous --json` | `symbol_diagnostics(reason="ambiguous")` |

We introduced seven review cases in an isolated copy of Project A.
Both the CLI and MCP surfaced all seven and preserved the 38 original explanations.
For example, a new document that explicitly required `Clock` in
`related_anchors` needed a local target. The original DNS reference stayed
explained.
