# Check contracts before merging

Run the same review locally and on a pull request. The report gives the
reviewer file names, line numbers and the applicable contract checks. It
requires Git and the CLI. It needs no MCP server, LLM or PR write token.

## Try a committed change

[Install ContractMesh 0.4.0 or later](../README.md#install). The CLI alone
can run the check. Run it from the root of a Git repository whose destination
branch already contains `contractmesh.yml`. Fetch the destination branch and
enough history to compute the merge base.

```bash
contractmesh pr check --base origin/main
contractmesh pr check --base origin/main --head feature/catalog --json
contractmesh pr check --base origin/main --fail-on-conflict
```

Suppose the destination has a confirmed contract linked to a service.
Its table contains the row below.

```markdown
| `rows` | Maximum 500 (`MAX_PAGE_ROWS`) |
```

Changing `MAX_PAGE_ROWS = 500` to `MAX_PAGE_ROWS = 1000` can produce this
finding even if the PR updates the table to say 1000.

```text
Potential conflict  src/catalog.py:12  MAX_PAGE_ROWS  500 -> 1000  docs/contracts/catalog.md:37
```

Check whether the decision is changing intentionally. If so, review the
contract, implementation and tests together.

## How the check works

1. Resolve `--base` to the destination commit and `--head` to the PR commit
   or merge preview (default `HEAD`). Paths come from the merge base through
   the head. Deletions count and a rename contributes both paths. Prefer a
   merge preview to include recent changes from the destination in the code.
2. Build a disposable index from regular Git blobs allowed by the destination
   policy. The destination supplies `contractmesh.yml`, `.contractmeshignore`,
   Markdown outside active proposals, bindings and obligation sidecars.
   The head supplies source files and active proposals. Changes to the
   baseline documents and policy are listed for human review. The working
   tree, Git index and local ContractMesh index stay untouched.
3. Run [obligations](obligations-model.md) on in-scope changes and list
   documentation impact and required reviews. Include the sidecars in the
   destination allowlist. A new or changed rule takes effect in subsequent
   reviews once it reaches the destination branch.
4. Review each changed, indexed feature once, grouping sibling artifacts.
   [Enable proposal providers and paths](spec-driven.md#enable-proposal-indexing)
   on the destination to check Spec Kit, Kiro and OpenSpec proposals.
   In-scope proposal files missing from the index, including deleted files
   and disabled providers, appear under `unindexed_proposals` for review.
5. Compare changed integer literals in indexed code with explicit minimums
   and maximums in linked, confirmed contracts or accepted ADRs. This narrow
   check requires the constant's exact uppercase identifier in backticks on
   the constraint line and a previous value matching the documented bound.
   Expressions, renamed constants, arbitrary behavior and unindexed files
   need separate review. Keep running the application's tests.

## Decide what blocks a merge

| Exit | Report status | Meaning |
| --- | --- | --- |
| 0 | `passed` | At least one applicable obligation or comparison ran without a blocking finding or review flag. |
| 0 | `review` | Inspect the evidence, outstanding references, changed decisions or warnings. |
| 0 | `not_assessed` | No applicable obligation or supported comparison ran and there are no other review flags. |
| 1 | `blocked` | A `block` obligation failed, or `--fail-on-conflict` was set and a potential conflict was detected. |
| 2 | `error` | The command could not complete, for example due to missing history or an invalid configuration. |

Start with the default settings. An unresolved obligation requests review.
Add `--fail-on-conflict` to either workflow if the team wants to stop on
heuristic findings too. A successful job alone cannot establish compliance.
Check coverage and excluded paths before drawing conclusions.

Use `--json` to capture the exact revisions in `git`, scoped `paths`,
`excluded_count`, `decision_changes`, `completion`, `documentation_impact`,
`proposals`, `code_limits`, `comparisons` and the `potential_conflicts` count.
The report may include proposal text and contract excerpts. Store it as
project data and avoid posting raw JSON to the CI log.

## Configure CI

Both examples assume a single Git history, a full clone and a versioned
policy. They pin the CLI to the same release from PyPI and require no
ContractMesh repository variables.

```bash
python -I -m pip install --no-deps "contractmesh==0.4.0"
```

- **GitHub Actions.** Copy [the workflow](examples/github-contractmesh.yml)
  to `.github/workflows/contractmesh.yml`. The
  [pull_request event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request)
  normally checks out the merge preview. The job uses the base SHA, read-only
  permissions and a [job summary](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#adding-a-job-summary).
- **Bitbucket Cloud.** Merge [the step](examples/bitbucket-pipelines.yml)
  into the appropriate `pull-requests` pipeline in `bitbucket-pipelines.yml`.
  Preserve existing steps and branch-specific rules. The
  [PR pipeline](https://support.atlassian.com/bitbucket-cloud/docs/pipeline-start-conditions/)
  merges the destination into the source before running. The check reads
  [`BITBUCKET_PR_DESTINATION_COMMIT`](https://support.atlassian.com/bitbucket-cloud/docs/variables-and-secrets/)
  and prints the report in the step log. Fork PRs do not trigger this pipeline.

Protect the workflow definition and review changes to CI and policy files.
Use unprivileged runners without deployment secrets. The command only returns
a process status. Configure required checks or merge restrictions in the host
if the team wants to enforce it before the lead merges through the web UI.

### Pin a Git commit

To test an unreleased fix, replace the PyPI install line with the script
below. Set `CONTRACTMESH_REF` to the full SHA of a reviewed commit in
`fabiodepin/contractmesh`. In GitHub Actions, map the repository variable
to the install step with `env`. In Bitbucket, use a repository variable.
Keep this value independent of the PR checkout.

```bash
set -eu
python -I - <<'PY'
import os
import re

if not re.fullmatch(r"[a-fA-F0-9]{40}", os.getenv("CONTRACTMESH_REF", "")):
    raise SystemExit("Set CONTRACTMESH_REF to a full commit SHA")
PY
python -I -m pip install --no-deps "contractmesh @ git+https://github.com/fabiodepin/contractmesh.git@${CONTRACTMESH_REF}"
```

For a private installation, use a pinned internal wheel instead.

## Workspaces with independent service repositories

Run the job on the service PR. Make a separate trusted checkout of the
workspace policy at a pinned revision and place the service checkout at
its declared repository path inside that workspace. For example, given
the repository name `api` and path `services/api`, run the following.

```bash
contractmesh --workspace /ci/workspace pr check --repo api --base "$PR_BASE"
```

Set `PR_BASE` to the service's destination SHA. The policy comes from the
parent workspace's committed `HEAD`. Both PR revisions, documents and
sidecars come from the selected service's Git history. Obligation and binding paths
are relative to the service root. Other repositories and uncommitted parent
files are outside this review.
