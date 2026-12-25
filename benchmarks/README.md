# ContractMesh regression benchmark

This offline benchmark exercises three public workflows on fictional data.
It checks whether each result matches the documented behavior and separately
measures how often ContractMesh flags a known risk. An expected abstention
can still be a missed risk.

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
```

The benchmark itself uses no network, model, API token or project data.
It creates temporary workspaces and a local Git repository. It never runs
the example application's code. The GitHub Actions checks job runs the
same command. The process exits with 1 if any outcome differs from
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
