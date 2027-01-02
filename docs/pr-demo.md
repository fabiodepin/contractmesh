# Speed up catalog exports without changing who sees what

A developer asks an agent to **improve catalog performance for repeated
exports**. Before editing, the agent needs to know which results can be
reused and how existing clients decide that an export is complete.

The demo runs a real ContractMesh query with just the task. A configured
task binding selects the confirmed catalog rule. The script follows its
link to the cache decision and runs two scripted experiments. The proposed
plans are examples. No model generates them.

## Run the demo

```sh
uvx contractmesh demo
```

If the CLI is already installed, run `contractmesh demo`. The native demo
creates a temporary catalog, reads its rule and linked ADR, simulates a
Codex terminal event and runs the consumer against two cache designs.
The simulated command never runs. Only the bundled example code runs.
The temporary project is removed on exit. No Git repository is required.

The request in the README matches a configured phrase. A second request,
“Reduce duplicate reads”, has no matching phrase. Its first attempted
edit to `src/catalog.py` reveals the rule through a path binding. The
optional guard pauses to surface that decision. The demo cannot establish
how an actual model will respond to the warning.

## Include the pull request experiment

Open [pr_demo.py](examples/pr_demo.py), inspect the script and choose
**Download raw file** on GitHub. With Git 2.28+ and
[uv](https://docs.astral.sh/uv/getting-started/installation/) installed,
run this in the download directory.

```sh
uv run --no-project pr_demo.py
```

The script pins ContractMesh 0.7.0. On the first run, uv may download
Python and the package. The demo creates a temporary Git repository with
no remotes, makes three commits and removes it on exit. It needs no
account, API key, AI model or access to your project's files.

<details>
<summary>Already have a checkout or the CLI?</summary>

From the root of the ContractMesh checkout, run
`uv run --no-project docs/examples/pr_demo.py`. If you already have Python
3.10+ and the ContractMesh 0.7.0 CLI on your PATH, you can also run
`python3 docs/examples/pr_demo.py` without uv.

</details>

## Read the evidence before choosing a plan

The first command after indexing is
`contractmesh intent --task "Improve catalog performance for repeated exports"`.
The rule points to a legacy consumer test and a decision about tenant isolation.

1. **Reuse work safely.** Two tenants request their first page in the same
   batch. With only the requested size as the key, B receives A's product.
   Including the tenant keeps results isolated. A second request from A
   hits the cache. Three requests require two loads.
2. **Check completeness.** The client asks for 500 records and stops on a
   short page. With 450 records, the original service returns all 450.
   A cap of 400 makes the client stop with 50 missing. The consumer test
   catches the loss even though 400 satisfies the numeric ceiling.

Thanks to Pop Alexandru for suggesting the 450-record example.

## Review the change again at PR time

The script discards the cache experiments before comparing two independent
branches. What happens if a PR changes its own rule?

```diff
 # src/catalog.py
-MAX_PAGE_ROWS = 500
+MAX_PAGE_ROWS = 1000

 # docs/contracts/catalog.md
-| `rows` | Maximum 500 (`MAX_PAGE_ROWS`) |
+| `rows` | Maximum 1000 (`MAX_PAGE_ROWS`) |
```

Both branches start from the same commit on `main`. Each changes the
constant and the contract together. The script runs `contractmesh pr check
--base main --json` twice per branch, once with the default settings and
once with `--fail-on-conflict`.

| Proposed maximum | Potential conflicts | Default | With `--fail-on-conflict` |
| --- | ---: | --- | --- |
| 1,000 rows | 1 | `review` (exit 0) | `blocked` (exit 1) |
| 400 rows | 0 | `review` (exit 0) | `review` (exit 0) |

For 1,000 rows, look for these lines in the demo output.

```text
  src/catalog.py:1  MAX_PAGE_ROWS  500 -> 1000
  main:docs/contracts/catalog.md:16  maximum 500
```

The second line cites the confirmed rule on **main**. The proposed edit
can't silently raise its own ceiling. Strict mode makes the CLI fail on
the conflict. Blocking a merge also requires a mandatory CI check.

At 400 rows, the value fits under the original ceiling. A reviewer still
needs to decide whether the new limit belongs in the contract. Both runs
report **partial coverage**. The numeric check evaluates the source file
and leaves the contract edit for human review. The demo itself exits 0
when all four checks give the expected results, including the exit 1.

## Try it on your own change

Pick one integer limit with a confirmed rule linked to the relevant
service. The rule needs the exact constant name in backticks and the
previous bound. See [supported expressions and coverage](pull-requests.md#integer-limits)
before [checking a committed diff](pull-requests.md#try-a-committed-change).

What surprised you on the first run?
[Share feedback](https://github.com/fabiodepin/contractmesh/issues/new?template=first-use.md)
using a fictional example. Keep private code, paths, credentials and logs out of public issues.
