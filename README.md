# ContractMesh

<!-- mcp-name: io.github.fabiodepin/contractmesh -->

[![Tests](https://github.com/fabiodepin/contractmesh/actions/workflows/checks.yml/badge.svg)](https://github.com/fabiodepin/contractmesh/actions/workflows/checks.yml)
[![PyPI](https://img.shields.io/pypi/v/contractmesh)](https://pypi.org/project/contractmesh/)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
![Local-first](https://img.shields.io/badge/local--first-yes-green.svg)
![MCP compatible](https://img.shields.io/badge/MCP-compatible-purple.svg)

**Find the rules a code change could break and the tests to run before you merge.**

ContractMesh links code to Markdown contracts, architecture decisions,
known gaps and tests. Use the local CLI or let your coding agent query
the index through the Model Context Protocol (MCP).

A team caps catalog pages at **500 rows**. A pull request raises the limit
to **1,000** and updates the contract in the same commit. ContractMesh
flags the change against the original rule so the reviewer can decide
whether to accept the new limit.

[Run the 500-row example](docs/pr-demo.md) with Git and uv. Compare two
local branches in a temporary repository, with no AI agent required.

[Ask your coding agent](#ask-your-coding-agent) · [Try the greeting demo](#try-the-demo) · [Use in your project](#use-in-your-project) · [MCP setup](#mcp-setup) · [PR checks](#check-contracts-on-a-pull-request) · [Benchmarks](#benchmarks)

## Install

### Ask your coding agent

Open your project in your IDE and paste this prompt. You can start with
just code and tests. Your agent can use the CLI before you configure MCP.

```text
Set up ContractMesh 0.5.1 or later. If missing, use pipx install "contractmesh[mcp]".
Upgrade an older pipx install with pipx upgrade contractmesh.
Run contractmesh self check. Preserve existing files.
Only run contractmesh init --here if contractmesh.yml is missing.
Show me which paths you'll index. Exclude secrets and generated files.
After I approve, run contractmesh sync, then contractmesh bootstrap --agent --top 5.
Read one group's code and tests. Propose one rule with file and line citations.
Show what the tests cover and what remains uncertain. Ask before saving.
```

### Install manually

Use Python 3.10+ and [pipx](https://pipx.pypa.io/).

```bash
pipx install "contractmesh[mcp]"
contractmesh self check
```

[Upgrading from 0.5.0 or 0.4.0?](#upgrade-to-051) Keep your existing configuration.

## Try the demo

**Can we greet a visitor with an empty name?** Try this in a directory
where `example-test` doesn't exist. You only need the CLI.

```bash
contractmesh init example-test --with-examples
cd example-test
contractmesh bootstrap --suggest --top 1
```

ContractMesh indexes the sample project and saves its suggestions under
`.contractmesh/generated/`. Look for these two lines in the terminal.

```text
test_greet_rejects_empty_name checks exception ValueError
tests/test_example.py:13
```

The [draft contract](contractmesh/templates/basic/docs/contracts/example-contract.md)
says the service returns a greeting. It leaves empty names unspecified.
The [test](contractmesh/templates/basic/tests/test_example.py#L13) expects
`ValueError`. Returning `"Hello, guest"` would break that test.

<details>
<summary>Reproduce the failure in the demo</summary>

Run the sample tests from `example-test` on macOS or Linux.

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
Restore the original line before continuing.

</details>

### First prompt

With [MCP configured](#mcp-setup) for `example-test`, ask your agent to
investigate the same change before editing anything.

> Call `preflight_change` and `related_tests` with `symbol="ExampleService.greet"`.
> Read the linked contract, gap and test. What would break if an empty name
> returned "Hello, guest"? Cite the files.

![The agent finds the contract, an open gap and the test that expects ValueError for an empty name.](docs/assets/preflight.gif)

The demo's open gap explains the high risk rating. The test supplies
the specific expectation. The animation shows a separate Python test run.

## Use in your project

### Choose what the agent can see

From **your own project root**, run `init` only if you don't already have
a `contractmesh.yml`. Leave out `--with-examples` to keep demo files out
of your project.

```bash
contractmesh init --here
contractmesh index --show-policy
```

Review `contractmesh.yml` and `.contractmeshignore`. Include the source,
test and documentation directories you want your agent to see. Exclude
secrets, private data and build output. An MCP client can retrieve
information from any indexed file. [Index policy guide](docs/manifest-reference.md#index-security-model)

### Build and check the index

```bash
contractmesh sync
contractmesh status
contractmesh check
```

`status` shows the index size and pending references. To check a specific
file, run `contractmesh index --explain PATH` with its relative path. Compare
`allowed` with `indexed_as` to see whether the file actually entered the
index. After adjusting the policy, run `contractmesh sync` again.

- **No contracts yet?** [Draft one from your tests](#start-without-existing-contracts).
- **Already have contracts?** [Ask about a change](#connect-your-agent) or [inspect unresolved links](#inspect-the-review-queue).
- **Reviewing a branch?** [Check the committed diff locally](#check-contracts-on-a-pull-request).

## Start without existing contracts

ContractMesh groups evidence from code and tests. Your IDE agent reads
the assertions and proposes rules for your team to review.

### Draft a contract with your IDE agent

```bash
contractmesh bootstrap --agent --top 5
```

Give the JSON to your agent, or ask it to call `bootstrap_review(limit=5)`
over MCP. Each group points to related files and lines to inspect.

> Pick one group. Read the implementation and test assertions. Use
> `contractmesh bootstrap --draft GROUP_ID` or `bootstrap_draft` to get the
> template. Cite the lines behind each rule, preserve the snapshot and
> preview the Markdown. Flag any rule without a test citation. Wait for
> my review before saving.

**Which limit did the test exercise?** In one project, a test sends 51
messages to 10 destinations and expects the request to fail. That's
**510 deliveries** but only **51 input messages**. The rejection exercises
the 500-delivery limit. The agent flagged the separate 500-message limit
as needing its own test.

![The agent separates two limits, flags a missing test citation and uses local Git history to find a related test in another project.](docs/assets/bootstrap.gif)

The CLI saves a draft only when you add `--save` to the proposal preview.
Your team decides which rules to adopt. See the [draft walkthrough](docs/bootstrap-with-ai.md#draft-one-contract),
[optional Git history](docs/bootstrap-with-ai.md#local-git-history) and
[results from four drafts](#bootstrap-results).

## MCP setup

From the indexed project root, run the command for your client. It prints
a server entry with absolute paths. Merge it into the indicated settings
file and keep machine-specific paths local.

| Client | Generate the entry | Settings file |
|---|---|---|
| Codex | `contractmesh mcp config --client codex` | `.codex/config.toml` in a trusted project |
| Cursor | `contractmesh mcp config --client cursor` | `.cursor/mcp.json` |
| Claude Code | `contractmesh mcp config --client claude-code` | `.mcp.json` |
| Claude Desktop | `contractmesh mcp config --client claude-desktop` | `claude_desktop_config.json` |

Restart the client and ask it to call `index_status`. Compare the document
count with `contractmesh status`. If you tried the demo, replace its workspace
path before asking about your own code.

[Manual JSON and TOML examples](docs/mcp-clients.md#manual-configuration) · [Troubleshooting](docs/mcp-clients.md#verify-the-connection) · [Glama](https://glama.ai/mcp/servers/fabiodepin/contractmesh)

### Connect your agent

For your first change, replace `PATH` with a file relative to the project root.

> Run `preflight_change(paths=["PATH"])`. Which documented rules apply?
> Cite the source of each rule, separate inferred links and suggest a
> regression test. Wait before editing.

| When | What to ask the agent |
|---|---|
| Before editing | Check `index_status` and run `preflight_change` with the symbol or paths. Read the linked decisions and gaps. |
| Across modules | Run `impact_analysis`. Separate direct contract links from inferred dependencies and local usages. |
| While testing | Use `related_tests` or `suggest_tests_for_diff` to select cases, then run them with the project's test runner. |
| Before finishing | Sync again. Review `documentation_impact` and run `completion_check` with just the paths changed for this task. |

Check how many obligations applied. In the greeting demo, `completion_check`
for `src/example.py` returns `passed` with **zero applicable obligations**.
The blank-name test still catches the behavior change.

### Keep the index current and guide your agent

Both integrations are optional. Run these from a trusted Git root after
reviewing the indexing policy.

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

## Spec-driven development

[Enable the providers and paths](docs/spec-driven.md#enable-proposal-indexing)
for Spec Kit, Kiro or OpenSpec. Suppose a catalog spec asks for 1,000 rows
per page and cites a confirmed contract that allows 500.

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

Revise the proposal or agree on a new limit with the team. The proposal
keeps its `proposed` status during review. An MCP agent can use
[`validate_change_spec`](docs/spec-driven.md#review-a-feature) for the same check.

## Check contracts on a pull request

What if the PR also edits the contract? ContractMesh uses the destination
branch's committed rules. Run this from the Git root with `origin/main`
available locally and `contractmesh.yml` committed on that branch.

```bash
contractmesh pr check --base origin/main
```

Selected lines from the report show the code change and the original rule.

```text
Review changes against the destination version of docs/contracts/catalog.md
  Potential conflict  src/catalog.py:1  MAX_PAGE_ROWS  500 -> 1000  docs/contracts/catalog.md:16
```

The [runnable example](docs/pr-demo.md) links the named constant to a confirmed rule. See
[which changes the checker supports](docs/pull-requests.md#integer-limits)
and [how to read coverage by file](docs/pull-requests.md#read-the-coverage-report).

### Bitbucket Cloud and GitHub

[Bitbucket Pipelines](docs/examples/bitbucket-pipelines.yml) and
[GitHub Actions](docs/examples/github-contractmesh.yml) can run the same
CLI check. Both examples fetch the full history.

![Local CLI simulation of Bitbucket and GitHub reviews. Strict mode flags 1,000 rows against a 500-row limit. The revised proposals pass.](docs/assets/spec-to-pr.gif)

A violated `block` obligation fails the check. Potential conflicts request
review by default. Add `--fail-on-conflict` to block them too. Inspect
`not_assessed` files separately and run the application's tests.

For an [agent-assisted PR review](docs/pr-reviews.md), add `--agent` and
ask your agent to compare each changed operation with the cited rule.
Publishing a comment requires `--publish`. After a merge,
[review proposed updates to the contracts](docs/spec-driven.md#after-a-merge).

## Inspect the review queue

```bash
contractmesh doctor --symbols --pending
```

This lists documented names that still need attention. With MCP, ask for
`symbol_diagnostics()`. Use [review filters](docs/retrieval-model.md#reviewing-symbol-references)
to inspect inferred explanations, project rules and human reviews separately.

## Results from two projects

We ran these checks locally on two anonymized codebases. Each exercise
measured a different part of the workflow.

### Bootstrap results

With existing documentation set aside, an IDE agent drafted nine rules
from four selected groups. Eight cited tests. We checked the 61 source
and test citations without running the application suites.
[See the draft examples and selection method](docs/project-results.md#drafting-the-first-contract).

### Results from local PR simulations

ContractMesh flagged six conflicting proposals and raised no alerts on six
compatible versions. The scenarios covered license capacity and page size
in three spec formats. [See the proposals and two code changes without a spec](docs/project-results.md#checking-proposals-and-pull-requests).

### Symbol resolution results

With one project's original documentation restored, 85 of 119 previously
unlinked names pointed to code or tests. The other 34 had explanations
from context or configuration. None of those explanations had a recorded
human review.

<details>
<summary>Watch how the review queue changed</summary>

![The 119 names split into 77 code links, 8 test links and 34 explanations. The preflight suggests a concurrency test for the last license seat.](docs/assets/symbol-review.gif)

</details>

[Trace the 119 names and the suggested concurrency test](docs/project-results.md#linking-documented-names-to-code-and-tests).

## Benchmarks

The offline benchmarks use fictional changes. On the fourth challenge,
an earlier revision flagged **13 of 40** previously unseen risks. After
those cases guided development, version 0.5.0 flagged **39 directly** and
suggested one possible rename for review. No compatible example triggered
an alert, though one remained inconclusive. The rerun measures progress
on familiar examples. Results on a new codebase may differ.

[Compare all five datasets](benchmarks/README.md#results-at-a-glance) · [Reproduce the results](benchmarks/README.md#reproduce-the-results) · [Scoring and limitations](benchmarks/README.md#how-to-read-the-scores)

## Trust model

ContractMesh distinguishes team decisions, proposed changes, generated
drafts and inferred links. Check each document's status and scope before
treating it as a rule. [How trust works](docs/trust-model.md)

## Security and privacy

ContractMesh builds the index locally. Your MCP client can share retrieved
content with its model provider. Check `contractmesh index --show-policy`
before connecting a client. Keep local indexes and credentials out of Git.
[Security and privacy guide](docs/security-privacy.md)

## Command reference

Use `contractmesh --help` to list commands and `contractmesh COMMAND --help`
for options. Run `contractmesh doctor` to troubleshoot an installation.

| Command | What it does |
|---|---|
| `contractmesh sync` | [Refresh the index](docs/automation.md) after local edits. |
| `contractmesh bootstrap --draft GROUP_ID` | Get a [draft template with sources](docs/bootstrap-with-ai.md#draft-one-contract). |
| `contractmesh spec validate PATH` | Review a [Spec Kit, Kiro or OpenSpec proposal](docs/spec-driven.md). |
| `contractmesh pr check --base REF` | Check [committed changes](docs/pull-requests.md) against the destination branch. |
| `contractmesh doctor --symbols --pending` | Find [references that still need review](docs/retrieval-model.md#reviewing-symbol-references). |

### MCP tools

See the [MCP tool reference](docs/mcp-clients.md#tool-surface) for query,
review and verification tools.

## Learn more

- [Documentation index](docs/README.md) and [architecture](docs/architecture.md)
- [Contributing and local development](CONTRIBUTING.md) and [release validation](docs/release-checklist.md)
- [Roadmap](ROADMAP.md) and [release notes](RELEASE_NOTES.md)

### Upgrade to 0.5.1

Run `pipx upgrade contractmesh` once. Keep your existing configuration.
From each workspace root, run the following commands and then restart
your MCP server. Rebuilding picks up Python tests next to source files.

```bash
contractmesh sync --force
contractmesh check
```

## License

ContractMesh is available under the [Apache License 2.0](LICENSE).
