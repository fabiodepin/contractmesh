# ContractMesh

<!-- mcp-name: io.github.fabiodepin/contractmesh -->

[![Tests](https://github.com/fabiodepin/contractmesh/actions/workflows/checks.yml/badge.svg)](https://github.com/fabiodepin/contractmesh/actions/workflows/checks.yml)
[![PyPI](https://img.shields.io/pypi/v/contractmesh)](https://pypi.org/project/contractmesh/)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
![Local-first](https://img.shields.io/badge/local--first-yes-green.svg)
![MCP compatible](https://img.shields.io/badge/MCP-compatible-purple.svg)

**Catch contract conflicts before you code and before you merge.**

ContractMesh connects code to behavioral contracts, architecture decisions,
known gaps, and tests. Query the local index from your terminal or give your
coding agent access through the Model Context Protocol (MCP).

**No contracts yet?** [Ask your IDE agent to draft one](#draft-a-contract-with-your-ide-agent).
ContractMesh groups evidence from code and tests. Your agent reads the
assertions and proposes rules with line citations for your team to review.

![A first run on two anonymized projects. Git history surfaces a test in Project B. In Project A, the agent separates the delivery limit from the input limit and flags the missing test citation. Eight of nine proposed rules cite tests.](docs/assets/bootstrap.gif)

A test sends **51 messages** to **10 destinations**. That exceeds the
500-delivery limit while staying below the 500-message limit. The agent
flagged the second rule for a separate check.
[See the results from four drafts](#bootstrap-results) across two anonymized
projects. The animation summarizes the CLI and MCP previews.
The application tests were not run.

[Install](#install) · [Try the demo](#try-the-demo) · [Connect your agent](#mcp-setup) · [Use in your project](#use-in-your-project) · [Spec review](#spec-driven-development) · [PR checks](#check-contracts-on-a-pull-request) · [Symbol resolution](#symbol-resolution-results)

## Install

### Ask your coding agent

Paste this into the agent already running in your IDE. The PyPI package
includes the full drafting workflow.

```text
Set up ContractMesh 0.5.0 or later in this project. Reuse a compatible
installation. If missing, run pipx install "contractmesh[mcp]". For an
older pipx installation, run pipx upgrade contractmesh.
Run contractmesh self check. Use contractmesh init --here only if
contractmesh.yml is missing. Preserve existing files.
Show me the proposed source and test roots before indexing. Exclude
secrets and generated files. Once approved, run contractmesh sync
and contractmesh bootstrap --agent --top 5. Pick one group and read
the implementation and test assertions. Use the selected group ID with
contractmesh bootstrap --draft GROUP_ID to get the proposal template.
Fill it with up to three rules and their citations. Show me the Markdown
preview and any rules without a test citation before saving a draft.
```

The CLI is enough to [draft a contract](#draft-a-contract-with-your-ide-agent).
[Connect MCP](#mcp-setup) to use the same workflow through your agent's tool list.

### Install manually

Use Python 3.10+ and [pipx](https://pipx.pypa.io/).

```bash
pipx install "contractmesh[mcp]"
contractmesh self check
```

ContractMesh 0.5.0 includes [assisted drafting](#start-without-existing-contracts),
[MCP configuration](#mcp-setup), [spec review](#spec-driven-development),
[pull request checks](#check-contracts-on-a-pull-request) and
[agent-assisted PR review](docs/pr-reviews.md).

### Upgrade from 0.4.0

Run `pipx upgrade contractmesh` once. Keep your existing configuration.
From each workspace root, run the following commands and then restart
your MCP server so the client can discover the new tools.

```bash
contractmesh sync --force
contractmesh check
```

## Try the demo

Create a disposable Python project with a contract, a known gap, and two
tests. For an existing codebase, [start with your own project](#use-in-your-project).

```bash
mkdir example-test
cd example-test
contractmesh init --here --template basic --with-examples
contractmesh sync
```

### MCP setup

[Browse the ContractMesh MCP tools on Glama](https://glama.ai/mcp/servers/fabiodepin/contractmesh).

Choose your client. The generator prints settings with absolute paths
and leaves your files untouched. Merge the entry with any existing servers.
For manual setup, replace both paths in the examples. On macOS or Linux,
run `command -v contractmesh` and `pwd` inside the project to find them.

<details>
<summary>Cursor and Claude Desktop · JSON</summary>

For **Cursor**, merge the output into `.cursor/mcp.json` in your project.

```bash
contractmesh mcp config --client cursor
```

For **Claude Desktop**, open `claude_desktop_config.json` under
**Settings → Developer → Edit Config** and merge the output there.

```bash
contractmesh mcp config --client claude-desktop
```

Both clients use the same JSON structure.

```json
{
  "mcpServers": {
    "contractmesh": {
      "command": "/absolute/path/to/contractmesh",
      "args": ["--workspace", "/absolute/path/to/example-test", "mcp"]
    }
  }
}
```

</details>

<details>
<summary>Claude Code · JSON</summary>

Merge the output into `.mcp.json` at the project root.

```bash
contractmesh mcp config --client claude-code
```

```json
{
  "mcpServers": {
    "contractmesh": {
      "type": "stdio",
      "command": "/absolute/path/to/contractmesh",
      "args": ["--workspace", "/absolute/path/to/example-test", "mcp"]
    }
  }
}
```

</details>

<details>
<summary>Codex · TOML</summary>

Add the generated section to `~/.codex/config.toml` or update the existing
`[mcp_servers.contractmesh]` section.

```bash
contractmesh mcp config --client codex
```

```toml
[mcp_servers.contractmesh]
command = "/absolute/path/to/contractmesh"
args = ["--workspace", "/absolute/path/to/example-test", "mcp"]
```

</details>

Keep machine-specific paths local. Restart your client and ask it to call
`index_status`. [More clients and troubleshooting](docs/mcp-clients.md)

### First prompt

> Before editing anything, call `preflight_change` and `related_tests` with
> `symbol="ExampleService.greet"`. Read the linked contract, gap, and test.
> What would break if a blank name returned "Hello, guest"? Cite the files.

The preflight card includes these lines.

```text
Risk: HIGH
Why: touches known enforcement gaps
Review: APP-CONTRACT-001, APP-KG-001
Run: TestExampleService
```

The sample gap is a placeholder that explains the risk rating. The
[draft contract](contractmesh/templates/basic/docs/contracts/example-contract.md)
leaves blank names unspecified. The [test](contractmesh/templates/basic/tests/test_example.py)
expects `ValueError`. Returning `"Hello, guest"` would change existing behavior.

<details>
<summary>Watch the Python example</summary>

![ContractMesh flags an open gap and finds the test that fails when a blank name returns a greeting instead of raising ValueError.](docs/assets/preflight.gif)

This animation condenses the MCP responses and a separate Python test run.

</details>

<details>
<summary>Reproduce the test failure without an MCP client</summary>

Run the baseline in `example-test` on macOS or Linux.

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Both tests pass. In `src/example.py`, change the blank-name branch.

```diff
-            raise ValueError("name is required")
+            return "Hello, guest"
```

Run the same command again. `test_greet_returns_message` still passes.
`test_greet_rejects_empty_name` fails with `AssertionError: ValueError not raised`.

</details>

## Start without existing contracts

After [indexing your project](#choose-what-the-agent-can-see), run
`contractmesh bootstrap --agent --top 5`.
ContractMesh groups observations by repository and file, pairs code with
matching tests, and [ranks the groups](docs/bootstrap-with-ai.md#review-order).
A limit enforced in code and referenced by a test ranks higher than a
constant with no visible use. Your IDE agent reads the evidence and drafts
the rules. Your team decides which behaviors to preserve.

### Bootstrap results

We simulated a first install in isolated copies of two real projects.
We call them **Project A** and **Project B** throughout this README. We kept
their indexing policies, source code, tests and local Git history.
We left out existing contracts, ADRs, known gaps, specs and indexes.

| What we measured | Project A | Project B |
| --- | ---: | ---: |
| Observations from code and tests | 590 | 1,752 |
| Groups to review | 215 | 794 |
| Additional code and test pairs found through Git | 8 | 18 |
| Drafts from manually selected groups | 2 | 2 |
| Proposed rules with a test citation | 4 of 5 | 4 of 4 |
| Citations to code and test lines | 34 | 27 |

**Project A · Which limit did the test exercise?** A test sends 51
messages to 10 destinations, producing 510 deliveries. It expects HTTP 422.
That exercises the 500-delivery limit while using only 51 input messages.
The agent kept the two rules separate. Here is one of them, translated
from the Markdown preview.

> Reject a copy request with more than 500 input messages. `S1:69` `S1:108`
>
> *No test cited for this rule.*

The agent suggested trying 500 and 501 messages with one destination.
Check which condition rejects the request, since both limits are 500.

**Project B · Which test should the agent read?** A service and a differently
named test changed together in six commits. With Git history enabled, the
service moved from 143rd to 43rd in the review queue. The agent read the
assertions and proposed two rules for a running execution after an accepted
progress report.

1. Keep the execution open while any agent is pending. `S1:1486` `S2:139`
2. Attempt to close it when the last agent finishes. `S1:1491` `S2:161`

<details>
<summary>How we checked the four drafts and the 26 additional test links</summary>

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

</details>

### Draft a contract with your IDE agent

[Review the indexing policy](#choose-what-the-agent-can-see) in your own
project, then paste this into the agent you already use. ContractMesh
needs no model credentials.

```text
Sync the index and review the top five groups with bootstrap_review(limit=5)
or contractmesh bootstrap --agent --top 5. Pick one behavior and explain why.
Request bootstrap_draft or contractmesh bootstrap --draft for that group.
Read the implementation and test assertions. Look for counterexamples.
Fill proposal_template with up to three rules, citing the lines behind each.
Keep the snapshot unchanged. Preview the proposal and show me the Markdown,
rules without test citations, open questions and the next test to run.
Wait for my review before saving the draft or adopting any rule.
```

<details>
<summary>Follow the same steps from the terminal or over MCP</summary>

```bash
contractmesh sync
contractmesh bootstrap --agent --top 5
```

Replace `GROUP_ID` with a returned group ID. The MCP equivalents are
`bootstrap_review(limit=5)` and `bootstrap_draft(group_id="GROUP_ID")`.

```bash
contractmesh bootstrap --draft GROUP_ID
```

Read the files in `sources_consulted`. Fill the returned `proposal_template`
and save it as `proposal.json`. Cite the primary file (`S1`) in every rule.
For example, `S1:69` points to line 69. Add test citations only for assertions
that exercise that rule. Preview the result with the following command or
pass the proposal to `bootstrap_draft` as `proposal`.

```bash
contractmesh bootstrap --draft GROUP_ID --proposal proposal.json
```

To include [local Git history](docs/bootstrap-with-ai.md#local-git-history),
add `--git-history 200` to all three bootstrap commands or `history_limit=200`
to each MCP call. History is off by default. To inspect all groups in JSON,
run `contractmesh bootstrap --suggest --dry-run`.

</details>

ContractMesh verifies cited locations against the current files and flags
rules without test citations. Review the meaning and run the relevant tests.
To save the Markdown, add `--save` to the CLI preview command. This writes
a file with `status: draft` in `.contractmesh/generated/bootstrap-drafts/`.
Adopting the contract in `docs/contracts/` is a separate team decision.
[See the proposal format and checks](docs/bootstrap-with-ai.md#draft-one-contract).

Each rule also gets a citation check.
For example, `size > 41 triggers BatchException` contradicts a cited guard
that throws at `size > 40`. A citation to the constant alone leaves the
behavior unverified. When the source contains a unique matching guard,
ContractMesh suggests the missing lines for you to inspect and resubmit.
For a specific input, the agent can propose a [concrete call](docs/bootstrap-with-ai.md#check-a-concrete-call)
with named arguments and an expected result. ContractMesh checks the cited
method without executing it. The verdict applies only to that input.
Use [independent review](docs/bootstrap-with-ai.md#independent-review)
to get a second opinion without sharing the author's notes or the first verdict.

The [offline regression benchmark](benchmarks/README.md) covers 33 fictional
cases. ContractMesh 0.5.0 flags **15 of 17 risks** under strict scoring.
Two additional advisories identify a likely rename and missing citations.
Both require review. Neither measure raised a false alarm in the 14 compatible cases.
Run `python -m scripts.benchmark` from an installed source checkout to
reproduce the results.

The first run on the separate [generalization benchmark](benchmarks/README.md#generalization-v1)
flagged **21 of 40 risks** including advisories. On those same cases ContractMesh
0.5.0 flags **36 of 40 directly** and **40 of 40
including advisories**. Two citation suggestions and two inferred renames
require review. There were no false alarms on the 40 compatible examples,
though five were inconclusive.

On the [second set of 40 pairs](benchmarks/README.md#generalization-v2),
the first run flagged **15 risks directly and 17 including advisories**.
On those same pairs ContractMesh 0.5.0 flags **37 directly
and 40 including advisories**. It distinguishes all ten symbol
contradictions from their compatible controls. It also catches a removed
TypeScript cap and a weakened Go condition even when the declared limits
stay the same. In Python it checks a draft against two linked constant
definitions and flags a possible rename through two local variables.
In Java it checks both ends of a duration range and counts UTF-16
code units in a sample SKU. Six rocket emoji reach a rejection threshold
of 12. For proposed changes it checks retention in days against a
documented limit in hours and accounts for a refund before creation.
For concrete examples it can follow an age check with an accompanying
adult, a whole-lot rule and a capped credit calculation. All 40 known
risks now have a signal. Three still require advisory review. No compatible
example raised an alarm, though three were inconclusive. Run
`python -m scripts.benchmark --dataset generalization-v2` to see the
breakdown by workflow and input.

On the [third set of 40 new pairs](benchmarks/README.md#generalization-v3),
the same engine flagged **10 risks directly and 13 including advisories**.
It signaled 12 of 20 risks that varied familiar checks and 1 of 20
that required additional reasoning. No compatible example raised an alarm,
but 19 were inconclusive.

[Rechecking those same cases](benchmarks/README.md#resolving-ordinal-references)
in 0.5.0 gives **37 direct detections and 40 including
advisories**. The [draft checker](benchmarks/README.md#checking-concrete-draft-examples)
catches a fare of 21 for seven rides when the first two are free and
each additional ride costs three.
The [PR checks](benchmarks/README.md#checking-returns-and-proposed-quantities)
catch a Go method that returns 24 for one specific request even though
the maximum stays at 20. They also catch a TypeScript method that computes
a capped value and then returns the original request. The
[symbol checks](docs/retrieval-model.md#ordinal-references)
catch all 10 contradictions, including a claim that the first of two
subjects is absent from a module. None of the 40 controls raised an alarm
and three remained inconclusive. Run
`python -m scripts.benchmark --dataset generalization-v3` to inspect the results.

On the [fourth challenge](benchmarks/README.md#generalization-v4), the
same revision flagged **13 of 40 previously unseen risks**. It detected
12 of 20 variations on familiar checks and one of 20 that called for
additional reasoning. No control raised an alarm, but 24 controls were
inconclusive. All 16 PR pairs received `not_assessed` on both sides.
For example, the checker missed a preview lasting two minutes and
31 seconds against a 150-second limit.

After those examples guided development, 0.5.0 flags **39 of 40 risks
directly** and one more as a possible rename. No compatible case raised an
alarm. One control remained inconclusive. These are regression results on
known examples. Run `python -m scripts.benchmark --dataset generalization-v4`
to inspect the current breakdown.

## Spec-driven development

A spec asks for **1,000 rows** per page. The contract allows **500**.
Watch ContractMesh flag the mismatch in Spec Kit, Kiro, and OpenSpec
proposals and on a [Bitbucket or GitHub pull request](#check-contracts-on-a-pull-request).

![ContractMesh flags 1,000 rows against a 500-row limit even when the PR changes the contract. Strict mode fails the check. Revising the three specs to 500 rows clears the conflict.](docs/assets/spec-to-pr.gif)

The animation simulates the [Bitbucket and GitHub checks](#bitbucket-cloud-and-github)
locally with the CLI.

A team wants to double the catalog page size. Its Spec Kit proposal in
`specs/001-catalog/spec.md` cites the service and a confirmed contract.

```markdown
# Catalog pagination

- **FR-001**: Return up to 1000 rows.
See `APP-CATALOG-001` and `CatalogService.page`.
```

[Enable the providers and paths](docs/spec-driven.md#enable-proposal-indexing)
you use in `contractmesh.yml`, then run the review from your project root.

```bash
contractmesh sync
contractmesh spec validate specs/001-catalog/spec.md
```

The CLI points to the proposed requirement and the line that sets the limit.

```text
Potential conflict [upper_bound]  1000 > 500 (rows)
  Proposed  specs/001-catalog/spec.md:3  Return up to 1000 rows.
  Existing  docs/contracts/catalog.md:15  | `rows` | Maximum 500 (`MAX_PAGE_ROWS`) |
```

The team can now decide whether to revise the requirement or change the
limit. Proposals retain `proposed` trust. ContractMesh takes
[minimums, maximums, and capacity rules](docs/spec-driven.md#review-potential-conflicts)
from active confirmed contracts and accepted architecture decision records (ADRs).

| Proposal format | Example path to pass to `spec validate` |
|---|---|
| Spec Kit | `specs/001-catalog/spec.md` |
| Kiro | `.kiro/specs/catalog/requirements.md` |
| OpenSpec | `openspec/changes/catalog/proposal.md` |

ContractMesh reviews the whole indexed feature, including OpenSpec deltas.
It resolves citations and runs preflight on linked targets. Use `--json`
or ask your MCP agent for the same evidence.

> Call `validate_change_spec(path="specs/001-catalog/spec.md")`. Cite the
> requirement and the existing rule, flag unresolved references, and list
> the tests I should run before changing the limit.

## Check contracts on a pull request

**What if a PR changes both the code and the rule?** In a separate example
without a spec, we raised `MAX_PAGE_ROWS` to 1,000 and updated the contract
in the same PR. ContractMesh still found the original limit of 500 on the
destination branch.

Run the CLI from the Git root with the destination branch available locally.

```bash
contractmesh pr check --base origin/main
```

Selected lines from the report show the code change and the original rule.

```text
Review changes against the destination version of docs/contracts/catalog.md
  Potential conflict  src/catalog.py:1  MAX_PAGE_ROWS  500 -> 1000  docs/contracts/catalog.md:15
```

This comparison requires an integer constant named in a linked decision.
The check also evaluates [contract obligations](docs/obligations-model.md),
lists required reviews, and validates changed proposals. It uses a temporary
index built with the destination's committed `contractmesh.yml`.

### Bitbucket Cloud and GitHub

| Run on a PR | Where to install the example | Where reviewers see the report |
|---|---|---|
| [Bitbucket Cloud Pipelines](docs/examples/bitbucket-pipelines.yml) | Add the step to `pull-requests` in `bitbucket-pipelines.yml` | Pipeline step log |
| [GitHub Actions](docs/examples/github-contractmesh.yml) | Copy the workflow to `.github/workflows/contractmesh.yml` | Job summary and log |

Both examples fetch the full history and install `contractmesh==0.5.0`
from PyPI. You can also [pin a reviewed Git commit](docs/pull-requests.md#pin-a-git-commit)
to test a change before release.

The job fails when a `block` obligation is violated. Potential conflicts
request review by default. Add `--fail-on-conflict` to make them blocking too.
Check the report even when CI passes. A `not_assessed` result means no
applicable obligation or supported comparison ran.
ContractMesh 0.5.0 also reports [coverage by changed file](docs/pull-requests.md#read-the-coverage-report).
Partial coverage requests `review` even when every completed check passes.
[See CI setup and exit codes](docs/pull-requests.md).

A Java or Python change from `MAX_ITEMS = 80`
to `MAX_ITEMS = 5 * 25` triggers a conflict with a linked maximum of 80,
even when the accompanying proposal stays within the limit. A Java PR can
also leave the field unchanged and replace its only use in
`return Math.min(count, MAX_ITEMS);` with a literal. The
[limit check](docs/pull-requests.md#integer-limits) reports the return line.
For expressions such as `MAX_ITEMS = 5 * batch_size`, ask the IDE agent to compare the change with
the decision and cite both lines. Its opinion can request review while
coverage stays unchanged.

ContractMesh 0.5.0 also checks [how a method applies a maximum](docs/pull-requests.md#changes-to-limit-enforcement).
Suppose a TypeScript method caps its return at 80. A PR lowers the constant
to 79 but starts returning the request directly. The declaration passes
its comparison. The method fails its own check because an input of 81
now returns 81.

If a PR renames `MAX_ITEMS` to `BATCH_LIMIT` and raises it to 125, the
report can trace matching reads in both revisions, including a Python
return that reads the new value through a chain of local variables.
An [inferred rename](docs/pull-requests.md#review-a-possible-rename)
requests review and leaves the coverage gap open, even in strict mode.

```bash
contractmesh pr check --base origin/main --agent
contractmesh pr check --base origin/main --agent-review review.json --markdown
contractmesh pr learn --from-json reviews.json --reviewer alex
```

Your IDE agent can [find the relevant passage](docs/pr-reviews.md#find-the-passage-for-a-particular-operation)
and [check whether each cited rule applies](docs/pr-reviews.md#decide-whether-a-rule-applies).
For directly linked files, the CLI and MCP suggest up to two excerpts
per changed line, with the reason and source coordinates for each match.
For example, changing a storage limit and displaying a usage chart can
touch the same field. The agent can mark the chart rule as `context_only`
without raising a conflict. ContractMesh validates each citation and
keeps the agent's reasoning in the local report.

[Review with your agent, publish a comment or learn from previous PRs](docs/pr-reviews.md).
Publishing to GitHub or Bitbucket Cloud requires an explicit `--publish`.
Recurring suggestions from human reviews stay separate from approved rules.

**After a merge**, sync the updated destination checkout. For a merged
proposal, run `contractmesh spec suggest-promotions PATH --merge SHA` to
[review which decisions to document](docs/spec-driven.md#after-a-merge).
The command reads local Git history and leaves edits and trust changes to a human.

### Results from local PR simulations

Across two projects, ContractMesh flagged **all six conflicting proposals**
and **none of the six compatible versions**.

<details>
<summary>See the scenarios and the two additional PRs without a spec</summary>

We tested each scenario in Spec Kit, Kiro, and OpenSpec against real
contracts in isolated project copies. Each column shows how many of the
three formats produced a potential conflict.

| Scenario | Conflicting proposal | Compatible proposal |
|---|---|---|
| [Project A](#symbol-resolution-results) has one license seat left | Create two mailboxes (3/3) | Create one mailbox (0/3) |
| Catalog pages allow up to 500 rows | Return 1,000 rows (3/3) | Return 500 rows (0/3) |

Two additional changes to the catalog constant triggered a finding without
a spec. One changed only the code. The other also raised the documented limit.
The catalog example uses fictional names. We ran the checks locally, outside
the hosted CI services.

</details>

## Symbol resolution results

In a separate run with Project A’s original documentation, **85 of 119**
previously unlinked names now point to code or tests. The other **34** have
explanations.

![Of 119 unlinked names in Project A, 85 now link to code or tests and 34 have explanations. The review queue has no pending references.](docs/assets/symbol-review.gif)

This animation summarizes the December 2026 index comparison and selected
CLI and MCP results. Each square represents one name. The mailbox diagram
shows what the suggested test expects.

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

**Zero pending** means the [review queue](#inspect-the-review-queue) was
empty under this project's rules. Of the 38 explanations, 35 were inferred
and 3 came from configuration. None had a recorded human review.

<details>
<summary>How we checked the 119 names against the final index</summary>

We checked each original document and symbol pair against the final
index using local snapshots from December 15 and 22, 2026.
The final index contained 1,062 code anchors and 663 test anchors. An
anchor points to a specific location in a file. All 22 names explicitly
requested in `related_anchors` had targets.

| Change | Result in Project A |
|---|---|
| [Look for declarations mentioned in documents](docs/retrieval-model.md#resolving-documented-symbols) within the allowed paths | Found 51 React/TSX and 20 Java names, covering 115 references. |
| [Recognize test references](docs/retrieval-model.md#test-references-and-symbol-diagnostics) | Linked 8 names to existing tests. |
| [Index PHP types and qualified Go methods](docs/retrieval-model.md#php-types-and-go-methods) | Allowing selected PHP directories added 3 PHP names. |
| [Resolve ambiguous declarations](docs/retrieval-model.md#resolving-ties) | Imports settled three references. A [document binding](docs/manifest-reference.md#symbol_bindings) selected one method from 37 candidates. |
| [Classify the remaining mentions](docs/manifest-reference.md#symbol_rules) | Context explained external APIs, labels, and intentional absences. Of the last 7 unclassified names, 4 had evidence in the text and 3 needed project rules for an external framework. |

These numbers measure link coverage in one workspace. A match can still be
wrong, and a link alone says nothing about whether the code honors the rule.

</details>

<details>
<summary>How ContractMesh distinguishes a Java type, a Go call site, and a UI label</summary>

**Which `Clock` does the DNS contract mean?** The document mentions DKIM.
Of 19 candidates, ContractMesh ranked the `java.time.Clock` import in the
DKIM service first. The React icon remained visible as an alternative.

In a separate check, six external references had an import in a file
explicitly linked by the document. [Contextual ranking](docs/retrieval-model.md#choosing-evidence-for-a-document)
put one of those files first in **6 of 6 cases**, up from **1 of 6**.
Two still had ties, which the report preserves.

**Where does Project A use `os.RemoveAll`?** Go's standard library owns
the declaration. ContractMesh suggested three local Go usages across the
workspace. For one cleanup function, `impact_analysis` showed the call
under [`local_usages`](docs/retrieval-model.md#local-usage-suggestions)
and left `contracts` empty. The agent gets a call site to inspect without
turning an inferred usage into a confirmed contract link.

**Does a button labeled `Login` imply a dependency on a `Login` component?**
In an isolated copy, adding a component with that name created no link to
the label. When we added a page that a contract described as absent,
[the context check](docs/retrieval-model.md#context-before-linking) flagged
a possible contradiction for review.

</details>

## Use in your project

For an existing workspace, follow the [upgrade steps](#upgrade-from-040)
and keep your indexing policy. For a new workspace, start below.

### Choose what the agent can see

From the project root, initialize the workspace once.

```bash
cd ~/projects/my-project
contractmesh init --here
contractmesh index --show-policy
```

`init` creates `contractmesh.yml`, ignore rules and empty knowledge
directories where needed. It reuses existing documentation paths and
suggests additional roots for you to approve. Only `--with-examples`
adds demo content.

Review `contractmesh.yml` and `.contractmeshignore` before indexing.
Every workspace needs an explicit `index.mode`. New workspaces use an
allowlist with at least one `include` rule. Denylist mode is opt-in.
See the [manifest reference](docs/manifest-reference.md#index-security-model).

### Build and check the index

```bash
contractmesh sync
contractmesh status
contractmesh check
```

`sync` builds the local index on first use. `status` reports index health
and review counts. `check` validates workspace configuration and knowledge
structure. To investigate a missing link, run `contractmesh index --explain src/example.py`
with the path to your file. An allowed file may have no indexed symbols.

If the index has no contracts yet, [draft one from code and tests](#start-without-existing-contracts).
To narrow the review to a class, try `contractmesh bootstrap --agent --focus BatchService`
with a symbol from your project.

### Keep the index current and guide your agent

Project A uses both optional integrations. Once you have reviewed
the indexing policy, you can enable either one from a trusted Git root.

```bash
contractmesh agents init    # Add or update a managed section in AGENTS.md
contractmesh hooks install  # Sync now and install local Git hooks
contractmesh hooks status
```

The hooks sync the working tree after commits, checkouts, merges, and
rewrites. The generated instructions tell agents to sync before and after
edits, so uncommitted changes count too. A repeat sync reuses a healthy,
unchanged index for up to 24 hours.

Existing custom hooks are preserved. See [workspace automation](docs/automation.md)
for hook managers, removal, and use outside Git.

### Connect your agent

Follow [MCP setup](#mcp-setup) from your own project root. If you tried the
demo, replace its server entry with the configuration for this workspace.
The optional `AGENTS.md` section guides the agent through a change.

| When | What to ask the agent |
|---|---|
| Before editing | Check `index_status` and run `preflight_change` with the symbol or paths. Read the linked decisions and gaps. |
| Across modules | Run `impact_analysis`. Separate direct contract links from inferred dependencies and local usages. |
| While testing | Use `related_tests` or `suggest_tests_for_diff` to select cases, then run them with the project's test runner. |
| Before finishing | Sync again. Review `documentation_impact` and run `completion_check` with just the paths changed for this task. |

Check how many obligations applied. In the greeting demo, `completion_check`
for `src/example.py` returns `passed` with **zero applicable obligations**.
The blank-name test still catches the behavior change.

For a branch review, try this prompt.

> Run `pr_impact` with `base="main"` and `head="HEAD"`. For each affected
> contract, show the changed file and the relevant test. Use
> `documentation_impact` with the same base and head and `include_worktree=false`
> to identify decisions we should revisit. Label inferred relationships separately.

## Inspect the review queue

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

Use the same [review filters](docs/retrieval-model.md#reviewing-symbol-references)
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

## Why ContractMesh?

Code search can find a method. A developer changing it still needs to know
which decisions constrain it, which edge cases are open, and which tests
exercise those decisions. ContractMesh brings those sources together and
keeps the links available in both directions, from a document to code and
from code back to its documentation.

### How it complements other tools

| If you already use | What ContractMesh adds |
|---|---|
| Code search, RAG, or a code graph | Connect a match to decisions, owners, gaps, and tests. |
| Agent memory | Trace a suggestion back to a versioned document or an inferred relationship. |
| A documentation portal | Retrieve the relevant section while planning or reviewing a change. |
| API contracts and tests | Surface intent, compatibility rules, and limits that tests may leave unspecified. |

## Trust model

An agent should be able to explain why it believes a rule applies.
ContractMesh keeps the source of each kind of evidence visible.

| Knowledge class | Example | How to use it |
|---|---|---|
| Explicit | A team decision in `docs/contracts/` or `docs/adrs/` | Check its scope, owner, and review status. |
| Proposed | A feature in `specs/001-catalog/spec.md` | Check the requested change against existing decisions. |
| Generated | A bootstrap suggestion under `.contractmesh/generated/` | Have a person review it before adopting it. |
| Inferred | A relationship discovered through an import or a call site | Follow the evidence to the source and verify it. |

For symbol diagnostics, `configured` means a project rule supplied the
explanation. Recording a [human review](docs/manifest-reference.md#symbol_rules)
is a separate decision. See the [trust model](docs/trust-model.md).

## Security and privacy

ContractMesh runs locally without a cloud backend. It does not upload
your repository or index to a ContractMesh service.

### The index is the MCP security boundary

An authorized MCP client may retrieve information from any indexed file.
Review the effective scope before connecting an agent. Keep secrets,
credentials, private keys, and infrastructure state outside the index.
Check `contractmesh.yml`, `.contractmeshignore`, and the output of
`contractmesh index --show-policy`. See [security and privacy](docs/security-privacy.md)
for deployment guidance.

## Workspace layout

| Path | Purpose | Commit to Git? |
|---|---|---|
| `contractmesh.yml` | Workspace manifest and indexing scope | Yes |
| `.contractmeshignore` | Extra paths excluded from indexing | Yes |
| `AGENTS.md` | Optional team instructions with a managed ContractMesh section | If shared |
| `docs/contracts/` | Explicit engineering contracts | Yes |
| `docs/adrs/` | Architecture Decision Records | Yes |
| `docs/known-gaps.md` | Known limitations, debt, and incomplete work | Yes |
| `.contractmesh/index/` and `.contractmesh/cache/` | Local index and sync state | No |
| `.contractmesh/generated/` | Generated drafts awaiting review | Usually no |
| `.contractmesh/mcp/` | Generated or local MCP configuration | Depends on configuration |

## MCP tools

Use these tools from Codex, Cursor, Claude Code, Gemini CLI, or another
[MCP client](docs/mcp-clients.md#tool-surface).

| Tool | Purpose |
|---|---|
| `fetch_hits` | Retrieve relevant explicit knowledge and repository evidence |
| `impact_analysis` | Identify contracts, components, and knowledge related to a proposed change |
| `related_tests` | Find tests for a symbol or behavior |
| `suggest_tests_for_diff` | Find tests and commands for changed paths |
| `index_status` | Inspect index health and global `symbol_review` counts |
| `symbol_diagnostics` | Inspect pending or explained references by reason, origin, or source |
| `orient_workspace` | Explore services, routes, and top contracts |
| `bootstrap_review` | Review ranked drafts without writing files. Optional `repo`, `focus`, `limit` and `history_limit` |
| `bootstrap_draft` | Prepare a group for the agent or preview its cited Markdown proposal |
| `bootstrap_verify` | Prepare a blind review and compare a reviewer's findings with source checks |
| `preflight_change` | Review contracts, gaps, tests, and risk before editing (`symbol` / `paths` / `contract_ids`) |
| `validate_change_spec` | Review a feature's references, preflight risk and potential conflicts with documented limits (`path`) |
| `suggest_spec_promotions` | Review durable outcomes after a merge (`path`, optional `merge` and `base`) |
| `completion_check` | Verify changed paths against contract obligations before marking done |
| `pr_impact` | Map a branch or pull-request diff to affected knowledge and tests |
| `review_pull_request` | Review a committed diff and validate agent citations against destination decisions |
| `learn_from_pr_reviews` | Find recurring requests in selected human reviews from a local export |
| `documentation_impact` | Identify evidence-based documentation review targets |

## Command reference

Use `contractmesh --help` for all commands and `contractmesh doctor --help`
for diagnostic options.

| Command | Run from | Purpose |
|---|---|---|
| `contractmesh init --here` | Project root | Initialize configuration and knowledge directories |
| `contractmesh init --here --with-examples` | Empty/demo dir | Also copy scaffold example code, tests, and demo contracts |
| `contractmesh bootstrap --suggest` | Initialized project | Save all ranked groups. Add `--dry-run` for JSON or `--repo NAME` to narrow the search. |
| `contractmesh bootstrap --agent` | Initialized project | Print a short review for your coding agent. Use `--top N` or `--focus TERM` to guide it. |
| `contractmesh bootstrap --draft GROUP_ID` | Indexed project | Get the template. Add `--proposal FILE` to preview and `--save` to save a draft. |
| `contractmesh index` | Initialized project | Build or refresh the local retrieval index |
| `contractmesh sync [--force] [--quiet]` | Initialized project | Refresh the index when needed |
| `contractmesh index --show-policy` | Initialized project | Inspect effective indexing rules |
| `contractmesh index --explain PATH` | Initialized project | Check coverage of a specific file |
| `contractmesh hooks install` / `status` / `uninstall` | Git root | Manage local post-operation hooks |
| `contractmesh agents init` | Initialized project | Create or update the ContractMesh section of AGENTS.md |
| `contractmesh status` | Initialized project | Inspect workspace and index state |
| `contractmesh check` | Initialized project | Validate workspace configuration and knowledge structure |
| `contractmesh spec validate PATH` | Indexed project | [Review a proposal](#spec-driven-development) against documented decisions and related tests |
| `contractmesh pr check --base REF` | Git root | [Check a PR](#check-contracts-on-a-pull-request) against the destination branch |
| `contractmesh spec suggest-promotions PATH --merge SHA` | Indexed Git project | [Suggest documentation updates](docs/spec-driven.md#after-a-merge) for human review |
| `contractmesh graph` | Initialized project | Export the indexed knowledge graph as JSON |
| `contractmesh mcp` | Initialized project | Start the MCP server for that workspace |
| `contractmesh mcp config --client CLIENT` | Initialized project | Print [client settings](#mcp-setup) for Cursor, Claude Code, Claude Desktop, or Codex |
| `contractmesh doctor` | Any directory | Diagnose installation and workspace setup |
| `contractmesh doctor --symbols [--json]` | Indexed project | Inspect [pending and explained references](docs/retrieval-model.md#reviewing-symbol-references), evidence and linked tests |
| `contractmesh self check` | Any directory | Validate the installed ContractMesh package and optional MCP runtime |
| `contractmesh check --release` | ContractMesh source checkout | Run maintainer and release validation |

## Learn more

- [Architecture](docs/architecture.md)
- [Documentation index](docs/README.md)
- [Trust model](docs/trust-model.md)
- [Spec-driven development](docs/spec-driven.md)
- [Pull request checks for Bitbucket Cloud and GitHub](docs/pull-requests.md)
- [Bootstrap with AI](docs/bootstrap-with-ai.md)
- [Workspace automation](docs/automation.md)
- [Manifest reference](docs/manifest-reference.md)
- [Retrieval model](docs/retrieval-model.md)
- [MCP client setup](docs/mcp-clients.md)
- [Security and privacy](docs/security-privacy.md)
- [Contributing](CONTRIBUTING.md)
- [Roadmap](ROADMAP.md)
- [Release notes](RELEASE_NOTES.md)

## Develop ContractMesh

For an editable install, clone the repository and use a virtual environment.

```bash
git clone https://github.com/fabiodepin/contractmesh.git
cd contractmesh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[mcp]"
contractmesh self check
```

Run a targeted unit test from the source checkout.

```bash
python3 -m unittest scripts.lib.test_symbol_review
```

See [Contributing](CONTRIBUTING.md) for the development workflow and use the
release validation command below for the complete maintained check set.

### Release validation

Maintainers and CI can run the release checks from a ContractMesh source checkout.

```bash
contractmesh check --release
```

| Command | Scope |
|---|---|
| `contractmesh self check` | Installed ContractMesh package and MCP dependencies |
| `contractmesh check` | The user's current ContractMesh workspace |
| `contractmesh check --release` | ContractMesh source tree and release requirements |

## Roadmap

See [ROADMAP.md](ROADMAP.md) for available capabilities, work in progress,
and planned features.

## License

ContractMesh is available under the [Apache License 2.0](LICENSE).
