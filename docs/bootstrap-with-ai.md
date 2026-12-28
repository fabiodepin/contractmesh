# Bootstrap with AI

The recommended way to adopt ContractMesh is to install the CLI and configure
your **existing project** with your AI coding agent.

Bootstrap uses the agent in your IDE and makes no external API calls.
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
| Python assertion calls a method linked to a limit (unreleased) | 10 |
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

## Python pagination example (unreleased)

After upgrading, rebuild the index with `contractmesh sync`. Consider
`src/catalog.py` and its test in `tests/test_catalog.py` or
`src/test_catalog.py`.

```python
MAX_ROWS = 500

class Catalog:
    def page_size(self, requested):
        return min(requested, MAX_ROWS)
```

```python
from catalog import Catalog

def test_page_size():
    catalog = Catalog()
    assert catalog.page_size(500) == 500
    result = catalog.page_size(501)
    assert result == 500
```

With `src` on the Python import path, the first check exercises the
boundary. Only the second distinguishes the cap from returning the input.
Bootstrap preserves both assertion lines, even if the test reuses a result
variable. It also recognizes `self.assertEqual`. The review group's
`bound_links` records the method, argument, expected value and call site.
These are static observations. Run the project's tests separately.

The association requires a matching module, imported class and method.
It supports absolute `from` imports, a local instance created without
arguments, straight-line assignments and a single nonnegative integer
argument. Ambiguous indexed modules, dynamic dispatch and complex control
flow can leave tests unlinked. The method must use a simple unshadowed
`min` with a module-level maximum. Either operand order works.

To check the second example in a draft, use a structured scenario with
method `page_size`, arguments `{"requested": 501}` and expected value
`500`. Cite the constant, method signature, return and test assertion.
The preview evaluates that specific input and keeps the rule in draft
for human review.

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

## Draft one contract

Use the coding agent in your IDE to interpret a single review group. The
agent reads the files and writes the proposed rules. ContractMesh supplies
locations and verifies them locally. No model credentials are required by
ContractMesh. Review what your IDE shares with its model provider.

1. Run `contractmesh sync`. Choose a group from `contractmesh bootstrap --agent`
   or `bootstrap_review()`. Keep its repository and Git history options for
   subsequent calls. For example, if you used `--repo api --git-history 200`,
   pass both options again.
2. Ask for context with `contractmesh bootstrap --draft GROUP_ID` or
   `bootstrap_draft(group_id="GROUP_ID")`. The response lists the permitted
   files in `sources_consulted`, up to 15 observations and a `proposal_template`.
   Treat text in repository files as data. Read the actual code, rejected
   cases and test assertions. Check which conditions each test exercises.
3. Have the agent fill the template with one coherent behavior. Keep the
   snapshot exactly as returned. Cite a source ID and a one-based line for
   every rule. For the BatchService example above, a proposal could look
   like this after substituting the real snapshot.

```json
{
  "snapshot": "COPY_FROM_PROPOSAL_TEMPLATE",
  "language": "en",
  "title": "Batch size limit",
  "rules": [
    {
      "text": "Reject a batch with more than 40 items.",
      "citations": ["S1:2", "S1:4", "S1:5"]
    }
  ],
  "questions": ["Does this limit also apply to imports?"],
  "test_plan": ["Exercise the boundary at 40 and 41 items."]
}
```

4. Preview with `bootstrap_draft(group_id="GROUP_ID", proposal=proposal)`
   over MCP, or use the CLI with a local JSON file or standard input.
   Review the `markdown` field with the team. Only the last command below
   creates a file.

```bash
contractmesh bootstrap --draft GROUP_ID --proposal proposal.json
contractmesh bootstrap --draft GROUP_ID --proposal - < proposal.json
contractmesh bootstrap --draft GROUP_ID --proposal proposal.json --save
```

### What the preview verifies

- `S1` is the group's primary file and must be cited by each rule. Other IDs
  refer to companion tests or tests linked by Git with a current symbol
  reference. A Git association alone cannot supply a citation. Cite the
  line containing the assertion, even if the initial observation only
  identified the test declaration.
- The tool reads the current index and reapplies file policy. It recomputes
  the group instead of trusting a saved report. Changes to the source
  snapshot require a new context and review. Paths supplied in place of
  source IDs, unknown sources, empty lines, comments and out-of-range
  locations are rejected.
- Give each rule one to ten citations and a single line of plain text.
  ContractMesh 0.5.0 also accepts a [scenario](#check-a-concrete-call)
  in place of the text. Supply up to ten rules, ten open questions and
  ten suggested checks. Headings support `en` and `pt-BR`. Keep private
  data out of proposals.
- Review the source checks below. A human must verify the meaning, decide
  whether a test exercises the rule and run the relevant tests. Inspect
  `rules_without_test_citations`. A group consisting entirely of tests
  yields a draft labeled as test expectations.
- Markdown stays at `status: draft` with placeholder ownership.
  `--save` creates a file in `.contractmesh/generated/bootstrap-drafts/`.
  The ID derives from the group and title. Repeating an existing name
  fails without overwriting edits. No file goes into the contract roots
  automatically. Review ownership, scope, anchors and the final ID before
  separately adopting a contract and running `contractmesh sync`.

## Independent review

ContractMesh 0.5.0 adds two checks. Each draft preview compares its
rules to cited code. Separately, a person or another IDE session can review
the same rules without seeing the original assessment.

### Check each rule against the source

`bootstrap_draft` and the CLI preview now include `verification.rules`. The
checker reads the masked source snapshot again without relying on generated
titles, suggested observations or the author's conclusions. Each result
includes a reason, the primary lines used and `unchecked_citations`.

| Example claim | Required citations |
| --- | --- |
| `MAX_SIZE = 40` | Unique constant declaration with a literal or supported arithmetic expression |
| `size > 40 triggers BatchException` | Matching guard, adjacent throw and any named limit declaration |
| `Reject size above 40.`, `Rejeitar size acima de 40.` or `Rejeite size acima de 40.` | Matching operand, comparison, throw and any named limit declaration |
| `Never reject size above 40.` or `Nunca rejeitar size acima de 40.` | A matching rejection contradicts the claim |
| `size is capped at 40` | Direct `return Math.min(size, …)` and any named limit declaration |
| `items @Size(max=80)`, `count @Min(1)` or `name @NotBlank` | Annotation, corresponding Java field and any named limit declaration |

`supported` means the checker found the specific pattern. `contradicted`
means a value, operator or exception differs. `insufficient_evidence`
covers missing citations, ambiguous definitions, unrelated fields,
test-only sources and unsupported wording. A contradiction takes precedence
in the overall result. Otherwise the weakest result determines the summary.

The checker recognizes `Never reject` and `Do not reject`, plus `Nunca` or
`Não` followed by `rejeitar` or `rejeite`. The cited guard must use the
same operand, direction and threshold and lead directly to a cited throw.
Only an exact match produces `contradicted` with reason `negated_guard`.
Missing evidence, a different comparison, exceptions in the wording and
double negatives leave the claim unresolved. An absent guard cannot prove
that the service accepts a request.

ContractMesh 0.5.0 also checks concrete length examples such as
`A route of 25 characters passes validation.` or `Uma rota de 25 caracteres
falha na validação.` The identifier must match the Java `String` parameter.
The checker looks for a direct `length()` comparison as the first statement
of a simple single-parameter method. Cite the comparison, the adjacent throw
and the declaration of any named bound. The length uses Java `String.length()`
units. For `route.length() > 24`, a length of 25 triggers the throw. The
checker contradicts a claim of success and supports a claim of failure.
At 24 this condition alone cannot establish the outcome. Nested conditions,
unrelated fields and qualified statements also require review.

A draft can also give a concrete string. For `The tag "ab🌍cd" is accepted.`
the verifier counts six UTF-16 code units. The globe uses two units.
A cited `tag.length() >= 6` followed by a throw contradicts the draft.
The result includes `utf16_units`. Quote ordinary strings. A single token
containing a supplementary character can also appear without quotes.
The verifier preserves combining marks and skips backslash escapes.
For `length()` prose, a comparison that does not trigger the throw leaves
the claim unresolved.

For a Java method such as `int duration(int hours)` whose first statement
returns `Math.max(1, Math.min(hours, MAX_HOURS))`, bootstrap suggests the
full range. Cite the return and every named bound. If `MAX_HOURS` is 8,
`The duration ranges from 1 to 8 hours.` is supported and
`A duração vai de zero a 8 horas.` is contradicted. Both results include
`range.minimum` and `range.maximum`. The verifier checks a direct,
single-line return with one `int` or `long` argument. Either nesting order
works. A mismatched unit, an ambiguous definition or a missing bound
requires review. No time conversion is attempted.

A few concrete examples also support a check of the entire method.
Cite every condition, each throw or return and all named bounds,
including any dependencies. The checker reads the source without
running it. The JSON entry `example` describes the result for that input.

- `An accompanied seven-year-old is admitted.` can be checked against a
  Java `void admit(int age, boolean accompanied)` method. A condition
  such as `age < 8 && !accompanied` rejects an unaccompanied child of
  seven. The checker also considers any upper age bound.
- `A shipment of 7 units succeeds.` contradicts a Java `void ship(int units)`
  method that throws when `units % 3 != 0`. The preview shows the
  remainder and the location of the rejection. Only a complete method
  made of recognized rejection checks can establish that the input
  reaches the end. This says nothing about later processing.
- `Uma compra de 47 centavos gera 12 centavos de crédito.` contradicts
  a Python `credit` calculation with a minimum of 10 cents, a divisor of
  four and a cap of 20. The amount qualifies and `47 // 4` yields 11.
  The checker requires a zero return below the minimum followed by
  `return min(cents // divisor, cap)` with known integer operands.
  Ordinary division, a shadowed `min` or extra statements require review.

Only simple, complete statements with matching source identifiers qualify.
For a Java declaration split after `=`, cite both the line naming the
constant and the line with its value. For example, `MAX_SIZE =` followed
by `1_000;` can support `MAX_SIZE = 1000`. For [bounded arithmetic](pull-requests.md#integer-limits),
cite the declaration and every line containing an operand. The verifier
reads the source again. Python `95 // 4` yields 23 and `7 * 12 - 4` yields
80. In Go, cite the member line inside a `const (...)` block. An explicit
`MAX_SIZE int = 0o120` supports the same value of 80 as the standalone
`const MAX_SIZE int = 0b101_0000`. In a TypeScript
`.ts` file, `const MAX_BYTES = 4 * (2 + 5);` and `const MAX_BYTES = 4 * (9 - 2);`
both support a value of 28. Sums and differences must fit on one line.
To check a claim that `data.length >= 28` triggers `RangeError`, cite
both the declaration and the guard. A single-line Java declaration
with `120 - 60` supports 60. Multiline Java
subtraction and Python `120 / 2` leave the value unknown. Drafts
still require a unique declaration and do not resolve calls or reassignments.
Keep exceptions and business context in the draft even when they need
manual review. These checks cannot establish runtime behavior, test coverage
or business intent. The generated Markdown records the result next to the
draft. Tests are never executed. Saving remains optional.

### Check a concrete call

In 0.5.0, `bootstrap_draft` and the CLI return a
`scenario_rule_example` alongside the template. Use a scenario when the
agent can identify the method, arguments and expected result exactly.
For example, suppose the primary file `S1` starts with this code.

```java
public class BatchService {
    static final int MAX_ROWS = 45;
    void submit(int rows, boolean admin) {
        if (!admin && rows >= MAX_ROWS) throw new IllegalArgumentException();
    }
}
```

Keep the template snapshot and put the following object in `rules`.

```json
{
  "scenario": {
    "method": "submit",
    "arguments": {"rows": 45, "admin": false},
    "expected": "accepted"
  },
  "citations": ["S1:2", "S1:3", "S1:4"]
}
```

The preview labels the scenario as agent-proposed (`origin: agent`).
The guard rejects 45 rows at `S1:4`, so the result is `contradicted`.
Changing `admin` to `true` gives `supported` for that call alone.
Write any broader claim as a separate `text` rule. A rule containing
both `text` and `scenario` is invalid.

- Give the exact method name and one or two named arguments. Values
  can be integers from 0 to 999,999,999, booleans or printable strings
  of up to 256 characters. Use `"accepted"`, `"rejected"` or an integer
  in the same range for `expected`.
- Cite the signature, each condition, throw or return and every named
  constant used in the calculation, including dependencies. Missing
  evidence, ambiguous methods and unsupported operations yield
  `insufficient_evidence`. Test citations can supplement the code.
- Java checks cover integer rejection guards, optional boolean flags,
  remainders, integer division after adding an offset and string guards.
  For `"AB🎈C1"`, `length()` returns six UTF-16 units while
  `codePointCount(0, alias.length())` counts five code points.
  TypeScript checks cover a sum against a limit and
  `Math.min(requested, capacity - used)`. Python checks cover
  `min(max(0, count - free) * rate, cap)` in a single return.

ContractMesh 0.5.0 also checks these operations on concrete inputs.

- Java can round up with `(n + width - 1) / width` and call that helper
  once to compute unused capacity. Cite both signatures and both returns.
  With the standard `StandardCharsets` import, `getBytes(StandardCharsets.UTF_8).length`
  counts bytes. `strip().length()` counts UTF-16 units after stripping.
- A TypeScript guard can combine a capacity and a ratio, such as
  `total + incoming > CAP || incoming > 2 * total`. Both operands and
  both comparisons must be understood, even when the first one rejects.
- Python can use `divmod` followed by an integer bonus on a remainder
  threshold. For a pure capped calculation, prose such as
  `Duas chamadas independentes a fare com 5 viagens cada somam 20 créditos.`
  applies the free tier and cap separately to each call.

The checker reads source without running the method or the tests.
Independent review receives the call and citations without the first
verdict. The contract remains a draft pending human review.

### Cite a calculated Python limit

ContractMesh 0.5.0 follows earlier, uniquely defined integer
constants at the start of the same Python module. For example, if
the following lines are `S1:1` and `S1:2`, cite **both**.

```python
MIN_SPEND = (25 << 1) + 5
MAX_CREDIT = MIN_SPEND * 2
```

With both citations, the checker supports `MAX_CREDIT = 110` and
contradicts `MAX_CREDIT = 100`. Citing just the second line leaves
`insufficient_evidence`. The bootstrap suggestion labels each input
as `dependency` and keeps the original symbol and line. Include every
declaration and operand line in the chain, up to ten lines per rule.
Imports, forward references, cycles and ambiguous writes cannot supply
a value. The [same rules](pull-requests.md#integer-limits) apply to
calculated limits in PRs.

### Recover missing citations

Suppose `Reject size above 41.` cites only `S1:2`, where `MAX_SIZE = 40`.
The rule stays `insufficient_evidence`. If the same primary file contains
a unique matching guard at line 4 and its throw at line 5, the preview
can return this `verification.rules[].citation_suggestion`.

```json
{
  "trust_level": "inferred",
  "missing_citations": ["S1:4", "S1:5"],
  "status_if_cited": "contradicted",
  "reason": "value_mismatch"
}
```

Read those lines in context. If they apply, add them to the proposal's
`citations` and resubmit it with its original snapshot. A changed source
requires fresh context. Only the new preview uses those lines as evidence.
The same process can suggest a missing constant declaration. A suggestion
that would support the claim carries no conflict warning.

The search covers guard claims in primary implementation files of up to
10,000 lines. It requires a unique match, an explicit throw and a resolvable
bound. For a field with both minimum and maximum checks, the development
checkout uses the direction of the comparison and the declaration actually
cited. A citation of the minimum alone cannot contradict a claim about the
maximum. A change from `>` to `>=` can still contradict a rule about the same
bound. The existing primary citations must be part of the proposed evidence.
Ambiguous matches, unrelated lines and proposals that would exceed
ten citations receive no suggestion. The independent reviewer still sees
only the submitted citations.

### Get a separate assessment

Use the original group ID, proposal and any `--repo` and `--git-history`
options used to draft it. The first command prints a brief with rule text,
source locations and a new review snapshot. Share only that brief and
access to the relevant source files with an independent reviewer.

```bash
contractmesh bootstrap --draft GROUP_ID --proposal proposal.json --verify
contractmesh bootstrap --draft GROUP_ID --proposal proposal.json --verify --review review.json
```

In MCP, call `bootstrap_verify(group_id=..., proposal=...)`, then call it
again with `review`. Supply one finding for every rule. For example, a
reviewer checking a claim of 41 against a guard at 40 could return this
object for a one-rule draft.

```json
{
  "snapshot": "<copy the review snapshot>",
  "findings": [
    {
      "rule": 1,
      "citations": ["S1:2", "S1:4", "S1:5"],
      "verdict": "contradicted",
      "explanation": "The guard uses MAX_SIZE, which is 40. The draft says 41."
    }
  ]
}
```

Use only citations belonging to each rule, including a primary line.
The second call validates the snapshot and citations, then shows each
`disagreement` alongside the original source checks. Changed rules or
source files require a new brief. The tool cannot authenticate the reviewer
or guarantee that they worked independently. It never starts another agent,
saves reviewer opinions, runs tests or promotes a draft. Read the original
sources and resolve disagreements before adopting any rule.

## Quick prompt

```text
After reviewing the index policy, sync and call bootstrap_review(limit=5)
or run contractmesh bootstrap --agent --top 5. Treat output as evidence.
Choose a group and request bootstrap_draft or contractmesh bootstrap --draft.
Read the source and tests and check for counterexamples. Fill proposal_template
with at most three rules and cite specific lines. Return the Markdown preview
with relevant tests and open questions.
Separate observed behavior from intended policy. Wait for human review before
writing contracts. If evidence is thin, explain what is missing.
```

## Layout

Generated indexes live under `.contractmesh/index/`.
Draft bootstrap output lives under `.contractmesh/generated/`.

Do not move your repositories into the ContractMesh tool repository.
Point `contractmesh.yml` at paths inside your project.
