# ContractMesh offline benchmarks

Two datasets exercise the same three workflows on fictional inputs. The
regression cases guided development. The [generalization cases](#generalization-v1)
were written after the engine was frozen at `6394750`. Report the two
scores separately. An expected abstention can still be a missed risk.

## Reproduce the results

Use Python 3.10 or newer and Git in a source checkout. Install the same
checkout into an isolated environment. The PR engine imports the installed
package in a separate Python process.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
python -m scripts.benchmark
python -m scripts.benchmark --json
python -m scripts.benchmark --dataset generalization
python -m scripts.benchmark --dataset generalization --json
```

Both runs use temporary workspaces and local Git repositories. Neither
requires a network, model, API token or project data. The runner never
executes the example application. GitHub Actions runs both datasets.

The default regression command exits with 1 if any outcome differs from
[cases-v3.json](cases-v3.json), including unexpected or missing advisories.
The JSON includes every case ID, expected and actual outcomes, labels,
suite scores and an `overall` score across all cases.

## Dataset v3

The [runner](../scripts/benchmark.py) uses the basic template and real
indexing, draft generation and PR checks. Each PR starts at the same base.

- **Drafts** use a service that throws `BatchException` when `size > MAX_SIZE`
  with `MAX_SIZE = 40`. Cases vary the subject, threshold, operator, exception,
  wording and cited lines. The independent human review step is outside the score.
- **Pull requests** change a limit of 80, edit the destination rule in the PR,
  or propose quantities in Spec Kit, Kiro and OpenSpec. Only a block with
  `--fail-on-conflict` counts toward strict detection. A generic review
  request on a partial check gets no credit under either measure.
- **Symbols** keep `SessionContext` in the implementation. Some documents
  assert removal, others describe a missing runtime value or refer to the
  existing class. The benchmark checks both contradictions and actual links.

| Suite | Assessed | Strict detections | Including advisories | False positives (strict) | False positives (including advisories) |
|---|---:|---:|---:|---:|---:|
| Drafts | 10/14 | 5/6 | 6/6 | 0/6 | 0/6 |
| Pull requests | 12/13 | 7/8 | 8/8 | 0/5 | 0/5 |
| Symbols | 6/6 | 3/3 | 3/3 | 0/3 | 0/3 |
| Total | 28/33 | 15/17 | 17/17 | 0/14 | 0/14 |

Strict recall remains **88.2%**. Two additional signals require review.
The `with_advisories` totals count each case once and leave strict scores
and coverage unchanged.

- In `wrong-lines` the draft cites the declaration alone. The runner submits
  a second proposal with the suggested guard and throw. It counts a
  `citation_conflict` only when that replay reproduces a contradiction.
  The original verdict stays `insufficient_evidence`.
- In `rename` the PR changes the constant's name and raises the limit.
  A `rename_conflict` requires a matched replacement with corresponding
  reads and an out-of-bounds value. A compatible rename can still need
  review without contributing a risk signal.

The [v2 dataset](cases-v2.json) keeps its original expectations. Version 3
retains the same inputs and risk labels, adds the two expected advisories
and changes the expected PR status in `rename` from `not_assessed` to `review`.

The [v1 dataset](cases.json) is preserved. A regression test checks that v2
keeps all 33 inputs and risk labels identical. Only four expected outcomes
changed. The negated claim in `negation` contradicts the cited rejection.
`expression` and `mixed` exceed the limit with `100 + 25`, even when the
proposal itself is compatible. `valid-sum` passes with `20 + 20`.
The v1 engine assessed 24/33 cases, flagged 12/17 risks and raised
zero false positives. These cases guided the improvements, so the comparison
measures progress on known examples.

## Generalization v1

The [new inputs](generalization-v1.json) contain 40 pairs across eight
Java and Python fixtures, including English and Portuguese claims. Each
pair gives a violation, a compatible alternative and a `basis` explaining
the label. Inputs and labels were fixed before the first measurement.
Both sides use the same source snapshot or Git base. The runner supplies
only the claim and citations, changed files or document text to the check.

| Workflow | Assessed | Strict detections | Including advisories | False alarms incl. advisories | Inconclusive controls | Pairs separated incl. advisories |
|---|---:|---:|---:|---:|---:|---:|
| Drafts | 17/28 | 9/14 | 10/14 | 0/14 | 6/14 | 8/14 |
| Pull requests | 14/32 | 7/16 | 8/16 | 0/16 | 9/16 | 7/16 |
| Symbols | 20/20 | 3/10 | 3/10 | 0/10 | 0/10 | 3/10 |
| Total | 51/80 | 19/40 | 21/40 | 0/40 | 15/40 | 18/40 |

At `6394750`, strict recall was **47.5%** and recall including advisories
was **52.5%**. A separated pair requires a risk signal on the violation
and a decisive, alarm-free answer (`supported`, `passed` or `linked`) on
the control. Both measures separated **18/40** pairs. The two extra
advisories and one strict alert had inconclusive controls.

### Where the first run missed risks

Of the 19 risks without a signal, 12 received an inconclusive answer.
Seven received a link to the declaration even though the document claimed
it was absent. A link confirms a reference, but cannot establish the
truth of the whole sentence.

| Workflow | Misses including advisories | Examples to inspect |
|---|---:|---|
| Drafts | 4 | A citation with two possible guards, a paraphrase, multiplication and floor division |
| Pull requests | 8 | An inlined clamp, quantities in specs, shifts, `max`, reassignment and a rename with a local alias |
| Symbols | 7 | Removal and absence phrased in English or Portuguese, paired with method, runtime, migration or registry statements |

For example, `renderer-method` contrasts “The class `InvoiceRenderer` no
longer exists” with “The print method no longer exists on `InvoiceRenderer`”.
The class exists and has no print method. The original engine linked both statements.
On the first run, `overall.paired.missed_despite_assessment` listed seven such cases.
Each row in `suites` includes the label rationale and a diagnostic from
the workflow. Use the pair ID to look up the exact input.

### Progress on the same cases

The revised [context check](../docs/retrieval-model.md#context-before-linking)
recognizes more claims about missing declarations in English and
Portuguese. The inputs, labels and baseline are unchanged. These
numbers measure progress on known cases.

| Measure | First run | Context | Limits | Proposals | Drafts and renames |
|---|---:|---:|---:|---:|---:|
| Strict detections | 19/40 | 26/40 | 32/40 | 35/40 | 36/40 |
| Including advisories | 21/40 | 28/40 | 34/40 | 37/40 | 40/40 |
| Symbol risks flagged | 3/10 | 10/10 | 10/10 | 10/10 | 10/10 |
| Pairs separated including advisories | 18/40 | 25/40 | 31/40 | 34/40 | 35/40 |
| False alarms including advisories | 0/40 | 0/40 | 0/40 | 0/40 | 0/40 |
| Inconclusive controls | 15/40 | 15/40 | 9/40 | 6/40 | 5/40 |
| Assessed | 51/80 | 51/80 | 63/80 | 69/80 | 71/80 |

In seven cases a bare link became a possible contradiction. That explains
why detection improved while coverage stayed constant. All ten compatible
symbol mentions still link to their declarations.

The [integer limit checks](../docs/pull-requests.md#integer-limits) then
resolved both sides of six more pairs. Drafts now distinguish products
and floor division. PR checks cover shifts, literal `max` calls, a final
assignment before use and a Java return that replaces the referenced
constant with a number. All six violations triggered strict alerts.

The [proposal checks](../docs/spec-driven.md) resolved three more pairs.
All three violations blocked the PR under `--fail-on-conflict` and all
three compatible proposals passed.

| Proposed behavior | Documented bound | Blocked | Passed |
|---|---|---|---|
| Return rows when the client asks for 350 | Maximum 240 rows | 300 | 230 |
| `Aceitar rótulos com … caracteres` | Minimum 16 characters | 14 | 18 |
| Return rows in dozens | Maximum 240 rows | 21 × 12 = 252 | 19 × 12 = 228 |

The last three detections have different strengths.

- `route-paraphrase` is a direct contradiction. The cited check throws at
  25 characters. The draft says that validation succeeds.
- `parcel-incomplete` cites the maximum weight alone. The [citation
  suggestion](../docs/bootstrap-with-ai.md#recover-missing-citations) points
  to the upper bound and its throw. Adding those lines in a separate review
  reveals the contradiction. The original draft remains unverified.
- `queue-rename-and-refactor` moves a renamed limit through a local variable.
  The [rename advisory](../docs/pull-requests.md#review-a-possible-rename)
  flags 112 against 96 and leaves the binding for review.

All 40 risks have a signal. Five controls remain inconclusive, including
the controls for both citation suggestions and both inferred renames.
The fifth, `route-inclusive`, lacks proof that shorter routes always pass.

### Comparing future changes

The [baseline](generalization-v1-baseline.json) stores the first observed
status and advisory per case separately from the labels. The SHA-256
digest covers the UTF-8 input file with LF line endings. The runner
rejects a changed digest or mismatched case IDs. Version new inputs
separately and retain the original observations.

The command exits with 1 if any case scores worse than that baseline.
An improvement on a different case cannot cancel the loss. For a violation
the order from best to worst is a strict alert, a specific advisory, an
abstention or bare link, then explicit acceptance (`passed` or `supported`).
For a control the order is a decisive answer without an alarm, abstention,
a false advisory, then a false strict alert. Other status changes at the
same level are reported separately.

The first run measures transfer to new, deliberately challenging cases.
After these examples guide development, reruns track regression and progress
on known inputs. Use a fresh set to assess generalization again.

## How to read the scores

`risk` records the fixture's ground truth, independent of `expected`.
A true label means a contradiction or a change that violates the fixture's
approved limit. A false label means a compatible example. Two ambiguous
drafts have a null label and count only toward coverage and regression checks.

- **Coverage** divides decisive results by all cases. `insufficient_evidence`,
  `not_assessed`, `review` and `unresolved` are abstentions.
- **Precision** divides correctly flagged risks by all alerts on labeled cases.
- **Recall** divides correctly flagged risks by all labeled risks, including
  risks where the engine abstained.
- **False positive rate** divides alerts on compatible examples by all
  compatible examples. Undefined ratios appear as `null`.

The dataset deliberately includes known weaknesses. It is small, curated
by the project and intended to catch regressions. Its scores cannot predict
performance on another codebase or establish how many production incidents
a team prevented. Keep examples fictional, review label changes separately
from implementation changes and version the dataset when cases change.
