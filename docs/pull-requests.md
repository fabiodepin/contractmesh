# Check contracts before merging

Run the same review locally and on a pull request. The report gives the
reviewer file names, line numbers and the applicable contract checks. It
requires Git and the CLI. It needs no MCP server, LLM or PR write token.

ContractMesh 0.5.0 also supports [agent-assisted review, optional
PR comments and learning from selected reviews](pr-reviews.md). The default
command stays local.

To see what happens when a PR changes both code and its contract,
[run the 500-row demo](pr-demo.md) in a temporary repository.

## Try a committed change

[Install ContractMesh 0.5.0 or later](../README.md#install). The CLI alone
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
5. Compare changed integer limits in indexed code with explicit minimums
   and maximums in linked, confirmed contracts or accepted ADRs. This narrow
   check requires the constant's exact uppercase identifier in backticks on
   the constraint line and a previous value matching the documented bound.
   Unsupported expressions, renamed constants, arbitrary behavior and unindexed files
   need separate review. Keep running the application's tests.

### Integer limits

In 0.5.0, the engine checks both revisions without
running project code. Operators follow the language's precedence rules.

- In TypeScript `.ts` files, the reader accepts decimal and hexadecimal
  integers, multiplication, and single-line addition and subtraction.
  For example, `3 + 4 * 7` yields 31 and `5 * (17 - 1)` yields 80.
  Sums and differences spanning operand lines, string concatenation,
  numeric separators, BigInt suffixes and other operators leave a gap.
- In Go, package constants can stand alone or appear on separate lines
  in a `const (...)` block. Each entry needs its own literal and may name
  a built-in integer type. The reader accepts decimal, binary (`0b`, `0B`)
  and explicit octal (`0o`, `0O`) literals. Binary and octal digits allow
  an underscore after the prefix or between digits. For example, both
  `MAX_ITEMS int = 0b101_0000` and `MAX_ITEMS int = 0o120` yield 80.
  Implicit initializers, `iota`, unknown types, out-of-range values and
  computed expressions leave a gap.
- Java supports addition and multiplication. Binary subtraction requires
  the declaration name and all operands on the same line. For example,
  `100 - 5 * 6` yields 70. In Java `//` starts a comment.
- Python supports addition, subtraction, multiplication, floor division
  (`//`) and shifts (`<<` and `>>`) by 0 through 29 bits. For example,
  `60 // 2 + 95` yields 125. With `PACKS = 7` and `UNITS = 12`, the limit
  `PACKS * UNITS - 4` changes from 80 to 87 when `UNITS` increases to 13.

Arithmetic is limited to eight nonnegative integer literals, four levels
of parentheses and 256 characters in the normalized expression. Every
intermediate and final value must be between 0 and 999,999,999. A negative
intermediate, division by zero, unsupported operators and incomplete
expressions leave a gap.
A Java `75` followed by `+ 50;` on the next line yields 125. If the linked
maximum is 80, the PR gets `review` by default and `blocked` with
`--fail-on-conflict`, even if the proposal asks for only 60.

The PR check also recognizes these patterns.

- A Python limit can depend on earlier uppercase integer constants in
  the same module. For `BASE_COUNT = 40` and `MAX_ITEMS = BASE_COUNT * 2`,
  changing only `BASE_COUNT` to 41 raises the limit from 80 to 82.
  The report keeps the declaration line and lists supporting names and
  lines under `baseline_dependencies` and `dependencies` when applicable.
  The reader follows simple, unconditional declarations at the start of
  the file, after an optional docstring and imports. It stops at executable
  statements or unsupported definitions. Each name must have one binding.
  The [evidence chain](bootstrap-with-ai.md#cite-a-calculated-python-limit)
  must fit within ten lines of citations.

- A Python module can initialize a limit with `min` or `max` of two to
  eight integer literals. The check inspects the syntax tree and requires
  a simple module preamble so earlier code cannot redefine the function.
- Consecutive assignments to the same Python module name can establish a
  final value. All writes must be simple, readable and unconditional.
  The checker requires a later read and rejects earlier reads, intervening
  statements and ambiguous bindings. It cites the final assignment.
- A Java PR can replace the only read of a `static final` integer field
  in `return Math.min(count, MAX_ITEMS);` with a literal. The PR may
  also remove the field's declaration line. All other lines must match.
  The checker requires one class, a unique method with one numeric input
  and the same direct return. Unused boolean parameters are allowed.
  `Math.min` checks an upper bound and `Math.max` checks a lower bound.
  The input range restricts which results can violate the rule.
  In `code_limits`, `declaration_line` and `baseline_line` refer to the
  original field and return. `declaration_removed` records the deletion,
  `clamp` identifies the operation and `line` points to the new return.

Python `60 / 2`, Java `5 - 6 + 2` and expressions that depend on an
imported value or project function produce `unsupported_expression`. If the base assignment itself cannot
be read, a changed limit gets `unsupported_baseline` with `baseline_reason`
and `baseline_line`. Neither case contributes a comparison or blocks a PR
by itself. Unchanged expressions do not create gaps on unrelated edits.

Java `0100` and Python `0o100` both mean 64. Java `1_000L` means 1000.
The check accepts nonnegative values up to 999,999,999. Unsupported syntax,
ambiguous numeric formats and incomplete statements require review.

### Changes to limit enforcement

In 0.5.0, a PR can trigger a separate comparison
when it changes how a method applies a documented maximum. The check
requires a linked class or receiver type and a unique constant whose
original value matches the approved maximum. The check recognizes the
following uses in the original method.

- **Java** checks a single `int` argument and an `int` result capped by
  a `static final int` field in the same class. With a maximum of 80,
  `Math.min(n, MAX_ITEMS) + 1` returns 81 for input 80.
  `Math.min(n + 1, MAX_ITEMS)` keeps the cap. Lowering the field to 79
  and adding 2 after the cap still returns 81. The checker handles
  nonnegative decimal increments on the input and result, in either
  argument order.
- **TypeScript (`.ts`)** checks a single-line return such as
  `return Math.min(count, MAX_ITEMS);` in a method with one `number`
  parameter. An outer `Math.max(0, ...)` preserves the maximum. A literal
  floor above the maximum violates it. A decimal adjustment to the cap
  works in either argument position. With a maximum of 80, the expression
  `Math.min(count, MAX_ITEMS + 1)` admits 81. The checker can also follow
  one local `const` initialized by the clamp and immediately followed by
  a return. Returning `count` bypasses the cap. Returning the local keeps
  it. JSON identifies the assignment in `binding_line` and the return
  in `line`. Mutable variables and extra statements require review.

  A local `const` can also hide a module constant. Suppose the module
  still declares `MAX_ITEMS = 80`. Inserting `const MAX_ITEMS = 84;`
  immediately before the same `return Math.min(count, MAX_ITEMS);`
  makes input 81 return 81. The checker requires the same class,
  method and parameter, an unchanged module declaration and a unique
  read. It reports one enforcement check with `binding_scope` set to
  `local`, `binding_value` set to 84 and the lines for both declarations
  and the return. A local in another method cannot establish the binding.
  A lone local in place of a removed module constant leaves an
  `unsupported_scope` gap.
- **Go** checks a method with one `int` parameter and an `int` result.
  A guard like `if n > MAX_ITEMS { return MAX_ITEMS }` followed by
  `return n` caps the result. With a maximum of 80, changing the condition
  to `n > MAX_ITEMS + 1` lets 81 through. Using `n >= MAX_ITEMS + 1`
  still caps integer requests at 80. The PR may add up to four simple
  equality checks before the guard. For `if n == 97 { return n }`,
  checking 81 alone would miss the bypass. The checker also evaluates 97
  and cites the matching branch if it produces a counterexample.
- **Python (unreleased)** recognizes an instance method that returns
  `min(requested, MAX_ROWS)` or `min(MAX_ROWS, requested)`. It matches
  the same class, method and parameter in the PR even when the new return
  no longer reads the constant. The method must have a single return,
  one parameter after `self` (unannotated or `int`), no decorators and
  an unshadowed built-in `min`. The baseline needs a single read of a
  module constant declared before the class.

  With a confirmed maximum of 500, lowering `MAX_ROWS` to 400 while
  replacing the return with `return requested` admits a request of 501
  unless the documented input range excludes it. The report checks the
  declaration and the return independently. Keeping the original clamp
  still satisfies the maximum. Replacing it with `return adjust(requested)`
  leaves an `unsupported_enforcement` gap. Even if the declaration passes,
  the result is `review` with partial coverage.

The checker also follows these operations on a previously capped value.

- Java can compute an integer bonus with a boolean parameter and two
  nonnegative literal amounts. The larger amount gives the highest result.
  JSON identifies the branch in `condition`. Adding a bonus after `Math.min`
  can exceed the limit even when adding it to the input would be safe.
- TypeScript can return the unmodified argument for one exact value, as in
  `return n === 97 ? n : capped;`. The checker tests that exception separately.
- Go can compare integer quotients with the same positive divisor. For
  `n / 4 > MAX_ITEMS / 4` and a limit of 80, inputs up to 83 pass through.
  Using `(n + 3) / 4` moves the threshold back to 80.
- A Python method can round up to a multiple with `((n + 5) // 6) * 6`.
  Rounding a capped value of 80 gives 84. Applying `min` last keeps the
  result at or below 80. The reader requires a single return, a unique
  module constant and an unshadowed `min`.

For all four languages, the checker restricts counterexamples to the
input range in the same decision section. It recognizes sentences such
as `Inputs range from 0 to 200.`, `Requests range from 0 to 200.` and
`Requests are integers from 0 to 200.`. JSON records both inclusive
endpoints and the source line in `input_range`. With a maximum of 80 and
requests from 0 to 80, a direct return cannot produce 81. Increasing
the input range to 0 through 81 makes that counterexample reachable.
A recognized range with invalid endpoints, qualifications or conflicting
bounds leaves an `unsupported_enforcement` gap with `input_range_lines`.

Returning the parameter directly removes the cap.
The checker derives a counterexample from the two method bodies without
executing PR code. Suppose the PR lowers `MAX_ITEMS` from 80 to 79 while
removing the cap. The report counts two comparisons. The declaration
satisfies the maximum, but input 81 returns 81. This conflict requests
`review` by default and becomes `blocked` with `--fail-on-conflict`.

JSON separates `limit_enforcement` from `code_limits`. An enforcement
comparison cites the base and head lines, the owner, method, constant and
destination rule. A conflict includes `counterexample.input` and
`counterexample.returned`. The CLI and Markdown report show the numbers.

The check requires a single use pattern in the original file and simple
method signatures. For a recognized cap whose replacement cannot be
verified, such as `return adjust(count);`, the report records an
`unsupported_enforcement` gap. The same gap can identify a changed
single-line return in a Java or Python file with a single class when both
versions reference the same unchanged limit in a unique return. This
diagnostic cites the lines without inferring a result. A passing declaration
comparison in that file then gives `partial` coverage and requests review.
Other languages,
multiple uses, lower bounds and arbitrary control flow need separate tests.

## Decide what blocks a merge

| Exit | Report status | Meaning |
| --- | --- | --- |
| 0 | `passed` | Every in-scope path received a check, with no recorded coverage gaps, blocking findings or review flags. |
| 0 | `review` | Inspect partial coverage, outstanding references, changed decisions or warnings. |
| 0 | `not_assessed` | No applicable obligation or supported comparison ran and there are no other review flags. |
| 1 | `blocked` | A `block` obligation failed, or `--fail-on-conflict` was set and a potential conflict was detected. |
| 2 | `error` | The command could not complete, for example due to missing history or an invalid configuration. |

Start with the default settings. An unresolved obligation requests review.
Add `--fail-on-conflict` to either workflow if the team wants to stop on
heuristic findings too. A successful job alone cannot establish compliance.
Check coverage and excluded paths before drawing conclusions.

Use `--json` to capture the exact revisions in `git`, scoped `paths`,
`excluded_count`, `coverage`, `decision_changes`, `completion`, `documentation_impact`,
`proposals`, `code_limits`, `limit_enforcement`, `inferred_renames`,
`comparisons` and the `potential_conflicts` count.
The report may include proposal text and contract excerpts. Store it as
project data and avoid posting raw JSON to the CI log.

### Read the coverage report

The report includes `coverage`. Partial coverage requests review.

`coverage.checked_paths` counts changed paths with at least one structural
check or quantitative comparison, including failed checks. `total_paths`
counts all changed paths in scope. Excluded paths stay outside both counts.
Look at `coverage.paths` for the checks (`obligation`, `proposal`,
`code_limit` or `limit_enforcement`) and gaps on each path. An unchanged proposal file can provide
context for its feature without counting toward changed paths.

| `coverage.status` | Meaning |
| --- | --- |
| `assessed` | Every path received a check and the engine recorded no gaps. Other behavior still needs tests. |
| `partial` | At least one check ran, but some path or recognized constraint still needs review. |
| `not_assessed` | No path received a supported check. |

For example, a page imports the required shell and a service changes
`MAX_ITEMS = 80` to `MAX_ITEMS = 5 * batch_size`. The shell check passes. For a
linked limit of 80, the service gets `unsupported_expression` with the
location of the rule. The engine does not evaluate the expression. The
report shows `partial` (1/2 paths) and requests `review` even with
`--fail-on-conflict`. A separate blocking finding still takes precedence.

Two changes in one file can also produce `partial` coverage (1/1 paths).
Check `gaps` for ambiguous assignments, removed or renamed constants,
baseline mismatches and [unmatched quantities](spec-driven.md).

### Explain an unchecked PR

In 0.5.0, read `review_reasons` separately from
`coverage.status`. A PR can have `status: review` solely because it edited
a destination decision (`decision_change`) while behavior remains
`not_assessed` with zero comparisons. A review request alone is insufficient
evidence of a conflict.

`coverage.paths[].gaps` retains specific failures from each check. Where
no check applies, the PR report identifies the first missing prerequisite
for comparing code limits. `coverage.gap_counts` counts occurrences across
in-scope files. A file can have multiple gaps.

| Reason | What to inspect |
| --- | --- |
| `decision_change`, `test_file`, `unsupported_file_type` | Review the document, test or other file directly. |
| `no_baseline_source`, `no_head_source` | One side lacks a regular source file, as with additions or deletions. |
| `no_code_anchor`, `no_linked_decision` | Inspect `anchor_reason` and check for a declaration or a direct contract or ADR link. |
| `local_reference` | A destination decision mentions a PR-local declaration. Confirm its scope and check the rule manually. |
| `partial_decision`, `no_active_decision` | Check the destination document's status. Partial decisions can provide agent context only. |
| `no_recognized_bound`, `no_comparable_field` | A linked decision lacks a supported bound or a single named constant for that bound. |
| `no_changed_limit`, `unmatched_limit`, `incompatible_binding` | Inspect the changed declaration or guard and the name and scope of the rule. |

ContractMesh 0.5.0 reports `local_anchors` for eligible changed
files missing from the regular index. They cover named TypeScript and
TSX exports, Java types and Vue components, with hints near changed
lines listed first. Each entry identifies its repository, file, source
lines and any unambiguous destination references. `outside_collection`
indicates a path outside the regular collector. `capacity` indicates
a documented declaration that had no space in the index. An unsupported
declaration or excluded source can leave a `no_code_anchor` gap.
A new file can have a declaration and still lack a baseline.
These inferred entries exist only for this review. They consume no
persistent anchor slots and never count as checks.

`coverage.excluded_by_reason` counts paths rejected by the destination
policy or path checks. Excluded filenames and contents stay out of the
report. With `--agent`, `coverage.agent_omissions` summarizes the reasons
in `semantic_review.skipped`, including file and line limits. These counts
may overlap. See [reviewing the evidence](pr-reviews.md).

A contract or ADR marked `status: partial` or `status: parcial` in the
front matter, or with an opening notice like `**Status: Partial**` after
the title, is ineligible for deterministic conflict checks. A partial
notice in an example or later section does not change document trust.

### Review a possible rename

In 0.5.0, a linked contract may still name `MAX_ITEMS`
after a PR replaces it with `BATCH_LIMIT`. Suppose the old value matches
the approved maximum of 80. If the new value is 125 and the same reads
now use the replacement, `inferred_renames` shows both declaration lines,
the paired read sites in `uses`, the destination decision and
`potential_conflict: true`. A compatible value still prompts a binding
review with `potential_conflict: false`.

The check requires one removed and one added constant in the same file.
It compares Python syntax trees for module-level assignments, or simple
Java `static final int` and `long` fields with otherwise unchanged source.
At least one matching read is required. Ambiguity, unsupported expressions,
changes to control flow or missing reads leave the original gap unresolved.
The scan skips files above 512,000 characters, files with 10,000 or more
newlines and candidates with more than 32 read sites.

In TypeScript, the checker looks for a module `const` with one direct
`Math.min` read in the same class and method. Only the name and initializer
may change. For a maximum of 80, replacing `MAX_ITEMS = 80` with
`PAGE_LIMIT = 3 * (30 - 1)` and updating the read produces an advisory
about 87. A value of 78 still requires a reviewer to confirm the new
name, with no conflict flag. Neither rename blocks by itself.

In Python, a rename can introduce up to four consecutive local assignments.
For example, a method returning `min(requested, MAX_ITEMS)` might now
contain the following statements.

```python
quota = QUEUE_CAP
available = quota
return min(requested, available)
```

Each local must copy the preceding name exactly once. The last one must
feed a direct return or a two-argument `min` or `max` with a parameter.
The checker substitutes the final read in memory and compares the remaining
syntax trees. Reassignment, shadowed builtins, extra uses, branches and
changed operations prevent inference.

In `uses`, `baseline_line` identifies the original read and `line` the read
in the return statement. A single assignment keeps `alias_line`. For a
longer chain, `alias_lines` lists all assignment lines in source order.

An inferred rename requests `review`. It leaves an `inferred_rename` gap,
adds no deterministic comparison and cannot block on its own, even with
`--fail-on-conflict`. Other blocking checks still apply. Inspect the usage
sites, confirm the intended limit and reconcile the identifier with the
team's decision. The destination version governs the current PR.

## Configure CI

Both examples assume a single Git history, a full clone and a versioned
policy. They pin the CLI to the same release from PyPI and require no
ContractMesh repository variables.

```bash
python -I -m pip install --no-deps "contractmesh==0.5.0"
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
Use unprivileged runners without deployment secrets. The example jobs report
the result without writing comments. Configure required checks or merge restrictions in the host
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
