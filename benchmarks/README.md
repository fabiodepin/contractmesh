# ContractMesh offline benchmarks

Five datasets test draft verification, pull request checks and symbol
resolution on fictional inputs. For examples from real codebases, see
[results from two projects](../docs/project-results.md).

## Results at a glance

The [original regression suite](#dataset-v3) has 33 cases. Version 0.5.0
flagged 15 of 17 risks directly. A citation suggestion and a possible
rename brought two more to a reviewer's attention. None of the 14
compatible cases raised an alarm. Two ambiguous cases count only toward
coverage.

Each challenge pairs 40 risks with 40 compatible examples, called controls.
The **first run** used the revision shown, before those examples guided
development. The **0.5.0 rerun** measures progress on the same, now familiar
inputs. Each row starts with a different revision and a different dataset.

| Challenge | First revision | First run including advisories | 0.5.0 direct | 0.5.0 advisory only | 0.5.0 inconclusive controls |
|---|---|---:|---:|---:|---:|
| [v1](#generalization-v1) | `6394750` | 21/40 | 36/40 | 4/40 | 5/40 |
| [v2](#generalization-v2) | `e7f9915` | 17/40 | 37/40 | 3/40 | 3/40 |
| [v3](#generalization-v3) | `cd0d41a` | 13/40 | 37/40 | 3/40 | 3/40 |
| [v4](#generalization-v4) | `075207e` | 13/40 | 39/40 | 1/40 | 1/40 |

No control raised an alarm in these reruns. An inconclusive control still
needs review. For example, in v4 a possible rename in `cistern-rename`
raised an advisory on the risky change while its compatible alternative
remained inconclusive. That leaves 39 pairs with both a risk signal and a
decisive, alarm-free answer on the control.

[How to read the scores](#how-to-read-the-scores) · [How to compare future changes](#comparing-future-changes)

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
python -m scripts.benchmark --dataset generalization-v2
python -m scripts.benchmark --dataset generalization-v2 --json
python -m scripts.benchmark --dataset generalization-v3
python -m scripts.benchmark --dataset generalization-v3 --json
python -m scripts.benchmark --dataset generalization-v4
python -m scripts.benchmark --dataset generalization-v4 --json
```

All five runs use temporary workspaces and local Git repositories. They
work offline without a model, API token or project data. The runner never
executes the example application. GitHub Actions checks each dataset.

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

## Generalization v2

The [second dataset](generalization-v2.json) has 40 new pairs across 12
fictional projects. It keeps the workflow mix and scoring from v1. Each
pair has one violation, one compatible control and a rationale fixed
before measuring the engine. The [first observations](generalization-v2-baseline.json)
come from `e7f9915`. The runner sends only the relevant artifacts to the
engine. The two variants share a source snapshot or destination commit.

| Workflow | Assessed | Strict detections | Including advisories | False alarms incl. advisories | Inconclusive controls | Pairs separated incl. advisories |
|---|---:|---:|---:|---:|---:|---:|
| Drafts | 12/28 | 6/14 | 7/14 | 0/14 | 8/14 | 6/14 |
| Pull requests | 16/32 | 8/16 | 9/16 | 0/16 | 8/16 | 8/16 |
| Symbols | 20/20 | 1/10 | 1/10 | 0/10 | 0/10 | 1/10 |
| Total | 48/80 | 15/40 | 17/40 | 0/40 | 16/40 | 15/40 |

The same engine flagged 40/40 risks including advisories on the familiar
v1 inputs. On v2, strict recall was **37.5%** and recall including
advisories was **42.5%**. The change in score reflects a different set of
questions. Both advisory controls remained inconclusive, so only 15 pairs
had a signal on the violation and a decisive answer on the control.

### What the second round tests

- **Drafts.** `pass-escort` changes whether a five-year-old travels with
  an adult. `stock-supplementary` tests a Java length limit with six emoji.
  `stock-partial-guard` earned a citation advisory when replaying the missing
  throw exposed an incorrect upper bound. Seven violations were unassessed.
- **Pull requests.** `locker-renamed-floor` earned a rename advisory after
  a change to a calculated cap. `locker-second-hop` uses two local variables.
  `mosaic-bypass` and `courier-branch` change enforcement without touching
  the named constant. Seven violations were unassessed.
- **Symbols.** Nine contradictions received an ordinary link. For example,
  `receipt-path` contrasts a claim about the main source tree with a claim
  about the test tree. Both linked to the same Java class. The first claim
  contradicts its actual location. A link alone counts as assessed, even
  when the detector misses a contradiction.

The CLI and JSON `by_input` section regroup the **same** 80 cases. Language
totals combine draft sources, changed code and symbol targets. Six PR pairs
change only a specification, two each for Spec Kit, Kiro and OpenSpec.
They have their own group. The language groups contain different tasks
and sample sizes, so their scores cannot rank language support.

| Input | Assessed | Strict | Including advisories | Inconclusive controls |
|---|---:|---:|---:|---:|
| Java | 12/24 | 4/12 | 5/12 | 6/12 |
| Python | 6/14 | 1/7 | 2/7 | 4/7 |
| TypeScript | 12/18 | 4/9 | 4/9 | 3/9 |
| Go | 10/12 | 2/6 | 2/6 | 1/6 |
| Specifications | 8/12 | 4/6 | 4/6 | 2/6 |

### Follow-up on the same v2 pairs

After adding package and module vocabulary and checking declaration
kinds, the engine detected **20/40 directly** and
**22/40 including advisories**. All five improvements involved symbols.
`manifest-type` and `manifest-pt` describe a Go package. `palette-export`
distinguishes a declaration from a default export. `planner-question` and
`planner-example` distinguish deletion from a question or a documentation
edit. The symbol score rose from 1/10 to 6/10.

Checking source paths raised the score to **22/40 directly** and **24/40
including advisories**. In `manifest-file` the struct appears in
`ManifestService.go`. The filename qualifies the claim without adding a
second reference. In `receipt-path` the declaration is under `src/main/java`.
The control refers to `src/test/java` and retains its link. The symbol
score reached 8/10.

Checking the next clause or sentence raised the score to **24/40
directly** and **26/40 including advisories**. In `receipt-reinstated`,
the document either says the class is still missing or describes its
restoration. In `palette-correction`, the sentence following a retraction
states whether the class was removed. The engine now distinguishes all
ten symbol pairs.

The [integer reader](../docs/pull-requests.md#integer-limits) now
separates three more pairs. In `packing-cap-expression`, the TypeScript
product `2 * 9` contradicts a draft cap of 19 and supports 18. In
`mosaic-hexadecimal`, `0x50` exceeds the maximum of 64 and `0x30` stays
below it. In `retention-subtraction`, Java `96 - 25` falls short of the
minimum of 72 hours and `96 - 23` satisfies it. The score reached
**27/40 directly** and **29/40 including advisories**.

Checking [the return value](../docs/pull-requests.md#changes-to-limit-enforcement)
separates two more PR pairs. In `mosaic-bypass`, removing the clamp lets
65 through a maximum of 64. Adding a lower floor keeps the upper bound.
In `courier-branch`, moving the threshold up by 10 lets 121 through a
maximum of 120. Switching from `>` to `>=` preserves the maximum.
These changes raised the score to **29/40 directly** and **31/40
including advisories**.

Two Python pairs then gained signals. In `voucher-dependent`,
`MIN_SPEND = (25 << 1) + 5` gives 55. Both declarations are cited, so
`MAX_CREDIT = MIN_SPEND * 2` contradicts 100 and supports 110.
In `locker-second-hop` the renamed limit reaches `min` through two
locals. A value of 72 exceeds 60 and earns an advisory. A value of 54
raises no alarm. Both versions need a reviewer to confirm the rename.
The score reached **30/40 directly** and **33/40 including advisories**.

Two Java drafts now have direct evidence for both sides of each pair.
In `stock-supplementary`, six copies of U+1F680 occupy 12 UTF-16 code
units. The condition `sku.length() >= MAX_CODE` therefore rejects the
example. In `pass-two-sided`, the inner `Math.min` caps the duration at
12 days and the outer `Math.max` sets a floor of one day. A draft starting
at zero contradicts that floor even though its upper bound is correct.
These cases raised the score to **32/40 directly** and **35/40 including advisories**.

Two more PR pairs now separate the proposed outcomes. In `retention-days`,
the linked decision defines one day as 24 hours. Keeping a record for two
days falls short of 72 hours. Three days meets the minimum. In
`locker-release`, a refund raises the balance from five to six credits.
Four creations cost eight credits, while three cost exactly six. These
changes raised the score to **34/40 directly** and **37/40 including advisories**.

Three more draft pairs now have direct evidence for both outcomes.
In `pass-escort` a five-year-old needs an accompanying adult. In
`stock-lot-size` six units meet the size bounds but leave a remainder of
two when packed in fours. Eight units fill two lots. In `voucher-round-down`
a purchase of 59 cents qualifies and earns `59 // 5 = 11` cents of credit.
The cap is 110 cents.

| Current results | Assessed | Strict detections | Including advisories | False alarms incl. advisories | Inconclusive controls | Pairs separated incl. advisories |
|---|---:|---:|---:|---:|---:|---:|
| Drafts | 26/28 | 13/14 | 14/14 | 0/14 | 1/14 | 13/14 |
| Pull requests | 28/32 | 14/16 | 16/16 | 0/16 | 2/16 | 14/16 |
| Symbols | 20/20 | 10/10 | 10/10 | 0/10 | 0/10 | 10/10 |
| Total | 74/80 | 37/40 | 40/40 | 0/40 | 3/40 | 37/40 |

Only the six outcomes in those three draft pairs changed in this update.
The remaining advisories concern a missing citation (`stock-partial-guard`)
and inferred renames (`locker-renamed-floor` and `locker-second-hop`).
Their controls remain inconclusive. These are repeat measurements on known
examples. The baseline tables preserve the first run.

## Generalization v3

The [third challenge](generalization-v3.json) uses 12 new fictional
projects and the same mix of workflows and input languages as v2. Each
of its 40 pairs changes just the claim or the proposed change against a
shared source or destination. The labels, rationale, cohort and rendered
inputs were fixed before the first run on `cd0d41a`. The
[first observations](generalization-v3-baseline.json) store the results
separately. The default regression dataset `cases-v3.json` is unchanged.

| Workflow | Assessed | Strict detections | Including advisories | False alarms incl. advisories | Inconclusive controls | Pairs separated incl. advisories |
|---|---:|---:|---:|---:|---:|---:|
| Drafts | 10/28 | 5/14 | 6/14 | 0/14 | 9/14 | 5/14 |
| Pull requests | 12/32 | 5/16 | 7/16 | 0/16 | 10/16 | 5/16 |
| Symbols | 20/20 | 0/10 | 0/10 | 0/10 | 0/10 | 0/10 |
| Total | 42/80 | 10/40 | 13/40 | 0/40 | 19/40 | 10/40 |

The same revision signals all 40 known risks in each earlier challenge.
On v3 strict recall was **25%** and recall including advisories was
**32.5%**. Replaying a missing throw in `studio-missing-throw` and
inferring the renames in `cycle-field-rename` and `spool-alias` added
three signals. Their controls remained inconclusive. Ten pairs had both
a signal on the risk and a decisive, alarm-free control.

### How far did earlier checks transfer?

Each cohort has seven draft, eight PR and five symbol pairs. The
`transfer` cases change inputs, phrasing or code structure within a
previously tested type of check. The `extension` cases add a reasoning
step such as combining two quantities, following an early return or
identifying which noun a sentence refers to. These are design labels.
The runner reports them in `by_cohort` and keeps them out of engine inputs.

| Cohort | Assessed | Strict | Including advisories | Inconclusive controls | Separated pairs |
|---|---:|---:|---:|---:|---:|
| Transfer | 28/40 | 9/20 | 12/20 | 6/20 | 9/20 |
| Extension | 14/40 | 1/20 | 1/20 | 13/20 | 1/20 |

For example, `badge-mixed-text` tests a Java string with letters, a digit
and a balloon. The checker correctly counted six UTF-16 units. In
`badge-code-points` the same string passes a five-code-point limit,
and the checker abstained. The one extension detected was
`spool-dependency`. Editing a block size alone raised the derived byte
cap from 32 to 40.

### What went undetected?

Of the 27 missed risks, 16 received no decisive assessment. The other
11 received a result that can hide the problem.

- In `panel-shared` a Kiro proposal displays seven cells in the header
  and 36 in the body at once. The PR passed with one comparison, even
  though the shared maximum is 42. The control displays 7 and 35.
- All ten symbol violations received ordinary links, as did their
  controls. For example, `scanner-negation` negates either the existence
  or the removal of a Java class. Both sentences resolve to the class.
  Each declaration was independently located before scoring its documents.
- Abstentions include a typed binary Go constant, parenthesized TypeScript
  products, billing by started quarter hours and a pooled ticket balance.
  The JSON diagnostics retain the reason for each outcome.

| Input | Assessed | Strict | Including advisories | Inconclusive controls |
|---|---:|---:|---:|---:|
| Java | 10/24 | 3/12 | 5/12 | 7/12 |
| Python | 10/14 | 3/7 | 4/7 | 2/7 |
| TypeScript | 6/18 | 0/9 | 0/9 | 6/9 |
| Go | 8/12 | 1/6 | 1/6 | 2/6 |
| Specifications | 8/12 | 3/6 | 3/6 | 2/6 |

The tables regroup the same cases. Each spec provider contributes two
pairs. The hand-authored cases probe particular failure modes, so the
scores cannot estimate performance across all repositories. Future
runs on these inputs measure progress against this first observation.

### Rechecking shared totals and Java returns

With the PR checks in `79df646`, ContractMesh detected **12 risks
directly and 15 including advisories** on the same 40 pairs. Exactly
three outcomes changed.

- In `panel-shared` the [display total](../docs/spec-driven.md) now
  combines both sections. Strict PR checks block `7 + 36 = 43 > 42`.
  The control still passes at `7 + 35 = 42`.
- In `cycle-after-cap` the [Java return check](../docs/pull-requests.md#changes-to-limit-enforcement)
  blocks a result of 61 for input 60. Adding one to the input before
  applying the cap passes. Both outcomes were previously inconclusive.

The run assessed 44/80 inputs and separated 12/40 pairs. None of the
40 controls raised an alarm and 18 remained inconclusive. These gains
measure progress on known cases. The tables above preserve the initial run.

### Checking scoped absence claims

The next run changed four outcomes from `linked` to `contradiction`.
The index already contained each declaration. The new checks use the
[subject and location of the claim](../docs/retrieval-model.md#scoped-absence-claims)
to decide whether the declaration contradicts the document.

| Pair | Evidence for the warning | Compatible statement |
|---|---|---|
| `tide-kind` | `TideGauge` is a struct in Go package `sample`. | The interface is absent. |
| `tide-tree` | The declaration is under `internal/sample`. | It is absent from `internal/mock`. |
| `chime-member` | This module declares the class `ChimePlayer`. | Its `stop` method is absent. |
| `trail-destination` | `src/TrailIndex.py` declares `TrailIndex`. | The declaration is missing from `src/old_index.py`. |

At `70ff0ab` the run detected **16/40 risks directly and 19/40 including
advisories**. It separated 16 pairs. Coverage remained 44/80 because a link
already counted as an assessment. All 40 control outcomes stayed the same,
with zero alarms and 18 inconclusive results. Six remaining risks still
received ordinary symbol links. Another 15 received no decisive assessment.

### Checking compound absence claims

At `40e06c0` five more outcomes changed from `linked` to
`contradiction`. The [compound claim checks](../docs/retrieval-model.md#compound-absence-claims)
compare each statement with a unique indexed declaration in the document's
repository. The other 75 outcomes are unchanged.

| Pair | Evidence for the warning | Compatible statement |
|---|---|---|
| `tide-exception` | Excluding `Legacy.go` leaves the declaration in `TideGauge.go`. | The claim excludes `TideGauge.go` itself. |
| `chime-coordination` | “Neither … nor” denies both definitions, including `ChimePlayer`. | “Unlike” singles out the class as present. |
| `chime-report` | The author confirms the quoted deletion and explicitly says the class is absent. | The author rejects the report and confirms presence. |
| `scanner-timeline` | After a return and a second removal the class is described as still absent. | The class returned and remains present. |
| `scanner-negation` | The author denies that the class still exists in the codebase. | The author denies its removal. |

That run yielded **21 direct detections and 24 including advisories**.
It separated 21 pairs, including 9 of the 10 symbol pairs. Coverage
stayed at 44/80 with zero alarms and 18 inconclusive controls.

### Checking computed and typed limits

The [integer reader](../docs/pull-requests.md#integer-limits) is shared
by PR checks and [draft verification](../docs/bootstrap-with-ai.md).
Three previously inconclusive pairs now have decisive outcomes on both
sides. The other 74 inputs retain their results.

| Pair | Risk | Compatible control |
|---|---|---|
| `panel-product` | `(6 + 3) * 5` allows 45 cells, exceeding the cap of 42. | `(6 + 2) * 5` allows 40. |
| `harbor-base` | The Go constant `const MAX_BERTHS int = 0b10101` allows 21 berths, exceeding the cap of 20. | `0b10011` allows 19. |
| `sweep-inclusive` | The draft says the first rejected length is 23. The guard uses `>=` and the limit is `3 * (2 + 6)`. | The draft identifies 24 and cites both the declaration and guard. |

At `0ff543e` the run detected **24/40 risks directly and 27/40 including
advisories**. It assessed 50/80 inputs and separated 24 pairs. No control
raised an alarm and 15 remained inconclusive.

### Checking returns and proposed quantities

Five more PR pairs now have decisive results on both sides. Three exercise
[changes to limit enforcement](../docs/pull-requests.md#changes-to-limit-enforcement)
and two use the [quantities in a proposed change](../docs/spec-driven.md).
Strict mode blocks each risky change and passes its control. The other 70
inputs retain their previous results.

| Pair | Risk | Compatible control |
|---|---|---|
| `panel-argument` | Adding one to the cap inside `Math.min` lets 43 cells through. | Subtracting one caps the result at 41. |
| `panel-local-cap` | The method computes a capped value but returns the request of 43. | Returning the local gives 42. |
| `harbor-early-return` | A special case returns 24 before the guard can enforce 20. | The exception returns 12. |
| `cycle-minute-scale` | The proposal asks for 3,601 minutes. The decision allows 60 hours of 60 minutes each. | 3,600 minutes meet the limit exactly. |
| `spool-pooled` | Three jobs require 12 tickets. Pooling 6 and 5 supplies 11. | Two jobs require 8 tickets. |

At `3cd65ba` the run detected **29/40 risks directly and 32/40
including advisories**. It assessed 60/80 inputs and separated 29 pairs.
No control raised an alarm and 10 remained inconclusive. Seven of the
eight remaining risks were draft claims with insufficient evidence.

### Checking concrete draft examples

ContractMesh 0.5.0 contradicts seven more draft claims and supports
their seven controls. The benchmark still uses the original sentences and
citations. It supplies no [structured calls](../docs/bootstrap-with-ai.md#check-a-concrete-call)
from an agent. The other 66 inputs retain their results.

| Pair | Risk | Compatible control |
|---|---|---|
| `studio-staff` | The guard rejects 18 visitors without staff status at the inclusive limit. | Staff can enter at 18. |
| `studio-quarter` | Billing 16 minutes as one block misses the partial block. | `(16 + 14) / 15` gives two blocks in Java. |
| `badge-sheets` | A run of 16 leaves a remainder of four when grouped by six. | 18 divides evenly and stays within the cap. |
| `badge-code-points` | Rejecting `AB🎈C1` counts six UTF-16 units. | The method uses five Unicode code points and accepts the alias. |
| `sweep-merge` | Adding eight to 17 exceeds the limit of 24. | Adding seven fits exactly. |
| `sweep-residual` | A request for nine cannot receive nine when 19 of 24 slots are taken. | Five slots remain. |
| `meter-free-tier` | Charging 21 for seven rides ignores the two free rides. | Five paid rides at three each cost 15. |

At `64148c0` the run detected **36/40 risks directly and 39/40 including
advisories**. It assessed 74/80 inputs and separated 36 pairs. No control
raised an alarm. Three controls remained inconclusive.

### Resolving ordinal references

The only change in the next run was `trail-referent/violation`. The
document says “Revisei a classe `TrailIndex` e o cache global.” The
[ordinal check](../docs/retrieval-model.md#ordinal-references) distinguishes
two possible conclusions.

| Next sentence | Result |
|---|---|
| A primeira não existe neste módulo. | Possible contradiction. The first subject is the class declared in `src/TrailIndex.py`. |
| O segundo não existe neste módulo. | The second subject is the cache. The link to the class stays intact. |

ContractMesh 0.5.0 detects **37/40 risks directly and 40/40
including advisories**. The run separates 37 pairs and assesses 74/80
inputs. Coverage stays the same because the previous link counted as an
assessment. None of the 40 controls raised an alarm. Three controls
remain inconclusive (`studio-missing-throw`, `cycle-field-rename` and
`spool-alias`). These results measure progress on known cases.

## Generalization v4

The [fourth challenge](generalization-v4.json) introduces 12 fictional
projects and 40 new pairs. Each pair shares its source and citations or
its destination commit. The risk labels, rationale, cohort and rendered
inputs were fixed before measuring `075207e`. The [first observations](generalization-v4-baseline.json)
are stored separately. On that revision the previous three challenges
each had 40 signals including advisories after guiding development.

| Workflow | Assessed | Strict detections | Including advisories | False alarms | Inconclusive controls | Pairs separated |
|---|---:|---:|---:|---:|---:|---:|
| Drafts | 13/28 | 7/14 | 7/14 | 0/14 | 8/14 | 6/14 |
| Pull requests | 0/32 | 0/16 | 0/16 | 0/16 | 16/16 | 0/16 |
| Symbols | 20/20 | 6/10 | 6/10 | 0/10 | 0/10 | 6/10 |
| Total | 33/80 | 13/40 | 13/40 | 0/40 | 24/40 | 12/40 |

Strict recall was **32.5%**. Advisories added no detections. The
engine flagged `glaze-denial` but abstained on the compatible wording,
so only 12 pairs had both an alert and a decisive, alarm-free control.
Of the 27 misses, 23 were abstentions. The other four received ordinary
links to symbols.

### Transfer to new examples

Each cohort contains seven draft, eight PR and five symbol pairs. The
first group varies the wording, input or implementation of familiar
checks. The second requires an additional step, such as tracking which
of two variables with the same name actually controls a return value.

| Cohort | Assessed | Risks detected | Inconclusive controls | Pairs separated |
|---|---:|---:|---:|---:|
| Transfer | 23/40 | 12/20 | 9/20 | 11/20 |
| Extension | 10/40 | 1/20 | 15/20 | 1/20 |

- **Drafts.** Each cohort includes four [structured calls](../docs/bootstrap-with-ai.md#check-a-concrete-call)
  and three prose claims. The JSON report groups these by `by_draft_format`.
  The expected value inside a call is the assertion being checked. The
  engine never receives the risk label or rationale. It detected 4/8
  structured risks and 3/6 prose risks. For instance, it handled a
  combining accent at a code-point boundary but missed a UTF-8 byte
  limit. The formats cover different examples, so these scores cannot
  determine which format works better on identical inputs.
- **Pull requests.** All ten code pairs and six proposal pairs returned
  `not_assessed` on both sides. The risk diagnostics include six
  `no_applicable_check`, five `no_supported_quantity`, two
  `removed_or_renamed` and one each of `unsupported_compound`,
  `multiple_assignments` and `unsupported_enforcement`. In `reel-mixed-units`,
  2 minutes and 31 seconds exceed 150 seconds while 2 minutes and 30
  seconds fit. A separate unscored test sends simple quantities to each
  of the four destinations and verifies both a block and a pass.
- **Symbols.** The checker distinguished a Go struct from a type alias
  in `lantern-alias`, the only extension it detected. It also resolved
  references to a second subject in both languages. The four misses were
  a move, named versus default exports, top-level versus nested classes
  and an exclusive statement about two subjects.

The input split matches v3, with 12 Java, 9 TypeScript, 7 Python, 6 Go
and 6 specification pairs. Spec Kit, Kiro and OpenSpec each supply two
pairs. The CLI and JSON reports regroup these same 80 inputs. These
hand-authored cases measure specific failure modes. Future runs on
them track progress on known inputs.

## Comparing future changes

Each baseline ([v1](generalization-v1-baseline.json), [v2](generalization-v2-baseline.json),
[v3](generalization-v3-baseline.json), [v4](generalization-v4-baseline.json))
stores the first observed status and advisory per case separately from the labels. The SHA-256
digest covers the UTF-8 input file with LF line endings. The runner
rejects a changed digest or mismatched case IDs. Version new inputs
separately and retain the original observations. For v2 through v4, a regression test
also checks the rendered inputs, including the final paths, code edits
and specification templates.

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
