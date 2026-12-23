# Bootstrap with AI

The recommended way to adopt ContractMesh is to install the CLI and configure
your **existing project** with your AI coding agent.

ContractMesh does not ship an autonomous agent and does not call external APIs.
Official prompts help Cursor, Claude Code, Gemini CLI, Cline, Roo, and other
agents propose an initial ContractMesh structure.

> **Trust:** ContractMesh can suggest knowledge, but only humans can confirm it.

## Recommended flow

1. Install ContractMesh (`pipx install "contractmesh[mcp]"` or `pip install "contractmesh[mcp]"`).
2. `cd` into your project (for example `my-project`).
3. Run `contractmesh init --here` (or let the agent run it).
4. Review `contractmesh.yml` and `.contractmeshignore`. Map each repository
   to its real source and test directories. Keep secrets and generated files
   outside the allowlist. Once the scope is approved, start with a short review.

```bash
contractmesh sync
contractmesh bootstrap --agent --top 5
```

Give that JSON to the agent already open in the project. An MCP client
can call `bootstrap_review(limit=5)` directly after sync. Both return a
short review with instructions, examples and file locations. Neither
writes suggestions or contacts an AI provider. The CLI can build a missing
index. The MCP tool only reads an existing one.

To preview or save the complete report, run the following commands.

```bash
contractmesh bootstrap --suggest --dry-run
contractmesh bootstrap --suggest
```

Review `.contractmesh/generated/bootstrap-suggestions/suggestions.json`.
Never copy drafts into `docs/contracts/` without human review.

5. Paste a bootstrap prompt from [prompts/](../prompts/).
6. Review every contract, ADR, and known gap.
7. Build and validate:

```bash
contractmesh index
contractmesh status
contractmesh check
contractmesh mcp
```

See [MCP client setup](mcp-clients.md) for Cursor and other clients.

## Review order

The full report preserves the flat `contracts` list. Each draft belongs to
one `review_groups` entry by ID. A group gathers observations from one
production file plus conventional test companions in the same repository.
Java maps `src/test/java/.../BatchServiceTest.java` or `BatchServiceTests.java`
to `src/main/java/.../BatchService.java`. Go, Python and JS/TS support
same-directory companions such as `batch_test.go`, `test_batch.py` and
`batch.spec.ts`. Tests without an exact counterpart stay in their own group.
Grouping is a navigation aid. A single file can contain unrelated rules.

| Signal | Points added once per group |
| --- | ---: |
| Guard, validation or enforced limit | 25 |
| More than one of those kinds | 5 |
| Constant linked to enforcement | 20 |
| Same constant applied at distinct sites | 10 |
| Test expectations | 20 |
| Multiple checks in one test | 5 |
| Companion test with enforcement in the source file | 5 |
| Java test mentions the linked `Class.MAX_NAME` or `Class.MIN_NAME` | 10 |
| Optional Git history shows at least three focused changes to the group file | 5 |
| Optional Git history links a test that also mentions the implementation symbol | 10 |

Groups with only declarations or wiring receive 5 or 2 points respectively.
High priority starts at 40, medium at 20. Ties sort by repository and path.
Each group exposes its score and signals. `bound_links` maps declarations to
use sites and qualified test references. A test mention does not prove an
assertion covers the limit. The score expresses review order only. All
observations remain drafts regardless of score.

`--repo` restricts the scan. `--focus` selects groups containing a path or
symbol fragment, ignoring case. `--top` accepts 1–20 and defaults to 10 for
the full report's `shortlist` and 5 for `--agent`. The full report keeps all
groups even when the shortlist is filtered. Agent output includes up to
three examples of different kinds per group with up to four locations
each. Check omission counts and read the files before making a proposal.

For example, use `contractmesh bootstrap --agent --repo api --focus MAX_SIZE`
or `bootstrap_review(repo="api", focus="MAX_SIZE")`. Ask your agent to check
the boundary at and above the limit, find exceptions and identify missing tests.

## Local Git history

History is opt-in for each review. Start with the same workspace and
compare the top groups with and without the Git signals.

```bash
contractmesh bootstrap --agent --top 5
contractmesh bootstrap --agent --top 5 --git-history
contractmesh bootstrap --suggest --git-history 100 --repo api --dry-run
```

The corresponding MCP call is `bootstrap_review(repo="api", history_limit=100)`.
Use a declared repository name. Omit `repo` for a workspace-wide review.
The CLI flag defaults to 200 commits when present. Both interfaces accept
1–500 commits per physical Git root. Zero disables history. This option is
independent of `index.git_mining`, which controls the evolution graph.

1. ContractMesh pins the current local `HEAD` for each root and selects the
   latest reachable single-parent commits in Git traversal order. Roots,
   shallow boundaries and merges do not count. The window applies before
   filtering by path. Changes on merged branches may be present.
2. Only paths already supplying current bootstrap evidence are eligible.
   Untracked files and files whose bytes differ from the regular file at
   `HEAD` keep their static observations. No Git bonus applies to those files.
   Paths are literal. Renames are not followed.
3. A focused change touches at most eight eligible files in one declared
   repository. Larger changes count in `changes` only. The review counts
   changes to the group's primary file and reports a link to any candidate
   test file changed alongside it in at least two focused commits. The two
   files must belong to the same declared repository.
4. The extra 10 points require the current test file to mention the indexed
   implementation symbol. The matcher skips comments, strings and import
   lines. A link with `reference: null` is a lead for investigation only.
   Each bonus applies once. Declarations and wiring alone receive no bonus.

For example, a test named `QuotaBoundaryTest` could change alongside
`QuotaService` in three commits. An agent can use the reported line to
inspect the service reference, then read the assertions before proposing
a rule. File history alone cannot identify which assertion changed or why.

The full report includes per-root heads and window status under
`git_history.repositories`. Each matching group includes up to three
sample commit IDs per count. Agent output limits test links to three per
group and reports omissions. Git evidence is `inferred`. It changes review
order and leaves the draft list and group membership intact. Missing Git,
an unavailable root or a timeout leaves that root's static ranking in place.
Shallow clones can supply partial results. Check `summary.git_history` for
these limitations. No fetch, patch text, commit subject or author data is
needed for this review.

## Review a suggestion

Start with a specific repository using `contractmesh bootstrap --suggest --repo api`
when `api` is a name in `contractmesh.yml`. The CLI shows one example per shortlisted group
and saves the full report. Each run replaces the previous report, including
when you filter by repository. `--dry-run` prints the same JSON to stdout and
leaves the report untouched. Both modes build the index if missing. Use
`--index` to force a rebuild.

For example, a Java service could contain the following lines.

```java
public class BatchService {
    private static final int MAX_SIZE = 40;
    public void check(int size) {
        if (size > MAX_SIZE) {
            throw new BusinessException("Too many items");
        }
    }
}
```

The corresponding `contracts` entry includes these fields.

```json
{
  "kind": "guard",
  "title": "size > MAX_SIZE (MAX_SIZE = 40) triggers BusinessException",
  "status": "draft",
  "trust_level": "draft",
  "source": "indexed",
  "related_anchors": ["BatchService"],
  "evidence": [
    {"path": "src/main/java/BatchService.java", "kind": "guard", "symbol": "size", "line": 4},
    {"path": "src/main/java/BatchService.java", "kind": "exception", "symbol": "BusinessException", "line": 5},
    {"path": "src/main/java/BatchService.java", "kind": "constant", "symbol": "MAX_SIZE", "line": 2}
  ]
}
```

Check the boundary with 40 and 41 items. Ask the owner which callers depend
on that behavior before making it a permanent contract. Evidence paths are
workspace-relative and lines start at 1.

## Scope and limits

- `test` collects simple assertions in Java, Go, Python and JavaScript/TypeScript
  tests. Bootstrap reads source locally and never runs the tests.
- `validation` binds common Java constraints such as `@NotEmpty`, `@Size`,
  `@Min` and `@Max` to adjacent fields. Java files under a repository's
  `src/main/java` can have constraints without any indexed symbol. For these
  files `source` is `validation_scan` and `related_anchors` is empty. This
  extra pass only looks for constraints and leaves the index unchanged.
- `guard` finds simple conditions followed immediately by a thrown exception.
  `limit` links a numeric bound to a matching `Math.min` or `Math.max` use.
  `declaration` marks an isolated `MIN_*` or `MAX_*` value as usage unverified.
- `http_surface` requires an annotated Java controller, a matching service
  field and a structural link. It describes wiring only.

The active index policy and `.contractmeshignore` apply to both passes.
`summary` lists file counts by source, skipped files by reason and drafts by
kind. A changed indexed file is skipped until you run `contractmesh sync`.
Unsupported languages, complex expressions and cross-file constants can
leave rules undiscovered. The scanner masks comments and strings and uses
local patterns. It cannot establish business intent, test success or coverage.
If no pattern matches, the draft list is empty. The `adrs` and `gaps` lists
remain empty and bootstrap assigns no owners. Only a human can promote a draft.

## Quick prompt

```text
After reviewing the index policy, sync and call bootstrap_review(limit=5)
or run contractmesh bootstrap --agent --top 5. Treat output as evidence.
Read the cited code and tests and check for counterexamples. Propose at most
three draft rules with file:line references, relevant tests and open questions.
Separate observed behavior from intended policy. Wait for human review before
writing contracts. If evidence is thin, explain what is missing.
```

## Layout

Generated indexes live under `.contractmesh/index/`.
Draft bootstrap output lives under `.contractmesh/generated/`.

Do not move your repositories into the ContractMesh tool repository.
Point `contractmesh.yml` at paths inside your project.
