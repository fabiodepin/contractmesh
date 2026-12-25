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
[cases.json](cases.json). The JSON includes every case ID, expected and
actual outcomes, labels and scores. Compare runs at the same dataset version.

## Dataset v1

The [runner](../scripts/benchmark.py) uses the basic template and real
indexing, draft generation and PR checks. Each PR starts at the same base.

- **Drafts** use a service that throws `BatchException` when `size > MAX_SIZE`
  with `MAX_SIZE = 40`. Cases vary the subject, threshold, operator, exception,
  wording and cited lines. The independent human review step is outside the score.
- **Pull requests** change a limit of 80, edit the destination rule in the PR,
  or propose quantities in Spec Kit, Kiro and OpenSpec. Only a block with
  `--fail-on-conflict` counts as a detected risk. A review request on a
  partial check gets no detection credit.
- **Symbols** keep `SessionContext` in the implementation. Some documents
  assert removal, others describe a missing runtime value or refer to the
  existing class. The benchmark checks both contradictions and actual links.

| Suite | Assessed | Risks flagged | Missed risks | False positives | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|
| Drafts | 9/14 | 4/6 | 2 | 0/6 | 100% | 66.7% |
| Pull requests | 9/13 | 5/8 | 3 | 0/5 | 100% | 62.5% |
| Symbols | 6/6 | 3/3 | 0 | 0/3 | 100% | 100% |

The five missed risks are visible in the JSON. A draft cites only a
declaration or uses a negation outside the supported language. A PR uses
an expression, renames a constant or mixes an expression with a compatible
proposal. Each needs review. None received a clean automated approval.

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
