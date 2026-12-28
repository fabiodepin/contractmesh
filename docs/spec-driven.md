# Spec-driven development and ContractMesh

[Install ContractMesh 0.4.0 or later](../README.md#install) to review a
proposal against existing contracts, ADRs, tests and known gaps. The CLI
reads local proposal files directly. You can also ask your MCP agent to
call `validate_change_spec`.

## Enable proposal indexing

Merge the providers you use into `contractmesh.yml`. Keep your existing
include and exclude rules and review each additional path before indexing.

```yaml
index:
  mode: allowlist
  include:
    - docs/**
    - src/**
    - tests/**
    - specs/**
    - .kiro/specs/**
    - openspec/changes/**
  spec_driven:
    - spec-kit
    - kiro
    - openspec
```

Omit `spec_driven` to disable the collectors. An enabled provider also needs
permission from the [index policy](manifest-reference.md#index-security-model).
Rules in `.contractmeshignore` apply. The collectors skip symlinked sources
and directories. Run `contractmesh sync` after changing the policy.

Discovery starts at the workspace root and each declared repository root.
For example, allow `web:.kiro/specs/**` for a repository named `web`.
The file path, repository and feature directory identify the proposal scope.

| Provider | Directory | Artifacts |
|---|---|---|
| [Spec Kit](https://github.com/github/spec-kit) | `specs/<feature>/` or `docs/specs/<feature>/` | `spec.md`, `plan.md`, `tasks.md` |
| [Kiro](https://kiro.dev/docs/specs/) | `.kiro/specs/<feature>/` | `requirements.md`, `bugfix.md`, `design.md`, `tasks.md` |
| [OpenSpec](https://github.com/Fission-AI/OpenSpec/blob/main/docs/concepts.md) | `openspec/changes/<change>/` | `proposal.md`, `design.md`, `tasks.md`, `specs/<capability>/spec.md` |

OpenSpec baseline specs and archived changes stay outside the proposal index.
Constitutions, custom layouts and tool-specific extensions are outside this
collector. Keep proposals out of `docs.contracts` and `docs.adrs`. Recognized
proposal paths are reserved even when their provider is disabled, so an
overlapping Markdown root cannot mark them as confirmed.

## Inspect a proposal

Suppose `specs/001-greeting/spec.md` in the [demo](../README.md#try-the-demo)
contains this proposed behavior.

```markdown
# Guest greeting

**Acceptance Scenarios**:
1. Given a blank name, when greeting a visitor, then return "Hello, guest".

## Functional Requirements
- **FR-001**: `ExampleService.greet` in `src/example.py` must accept a blank name.
```

```bash
contractmesh sync
contractmesh status
contractmesh index --explain specs/001-greeting/spec.md
```

The last command reports `indexed_as: change_spec` and `trust_level: proposed`.
Under `change_spec`, look for the acceptance criterion on line 4, the
requirement `FR-001` on line 7 and both references on line 7.
Line numbers start at 1 in the original file. The output reflects the last
index build. `change_spec_count` counts files, so a plan and a spec in one
feature contribute two files.

## Review a feature

Run the review on any indexed file in the feature directory.

```bash
contractmesh spec validate specs/001-greeting/spec.md
contractmesh spec validate specs/001-greeting/spec.md --json
```

The JSON matches `validate_change_spec(path="specs/001-greeting/spec.md")` in
MCP. In the example, look for `ExampleService.greet` on line 7 and the
suggested test file `tests/test_example.py`. Open the test and compare its
expected `ValueError` with the proposal's guest greeting. A reviewer decides
whether to change the rule. The tool does not run tests or approve changes.

- `artifacts` lists indexed siblings under the same provider and feature
  directory, including OpenSpec deltas. `references` groups repeated citations
  and retains every source location. Requirement IDs resolve within the
  feature only. Use `index --explain PATH` for the full requirements and criteria.
- Paths match indexed workspace or repository paths. Document IDs and symbols
  require unique matches. A `class_only` match supports preflight on the class.
  The method itself is unverified. Ambiguous names, unknown references and
  single-word labels remain visible in `pending_references`.
- `preflights` includes the targets, evidence IDs, risk and confirmation policy.
  `risk` is the highest risk returned. Review each document's trust and status.
  `known_gap_ids` lists IDs found in a unique indexed gap register.
  `unverified_gap_ids` keeps other mentions separate. Suggested tests and
  related gaps can concern other behavior in the same service.
- `status` is `review` when preflight ran with no pending references,
  `partial` for pending citations or skipped symbols, or `no_targets` when
  preflight had no eligible target. In the last case `risk` is `null`.
  At most 12 distinct symbols get a preflight. Review `skipped_symbols`
  individually.

Exit code 0 means a report was produced. Invalid paths, disabled providers
and missing or stale proposal data return an error and a nonzero exit code.
Run `contractmesh sync` after edits. Validation is read-only and uses the
last index, checking the proposal files and returned evidence for changes.

### Review potential conflicts

Suppose a confirmed contract at `docs/contracts/catalog.md` contains a
table row `| items | Maximum 80 |`. A proposed requirement says
`FR-012: Permit 120 items.` and cites that contract. The report includes
the arithmetic and a location for each side.

```text
Potential conflict [upper_bound]  120 > 80 (items)
  Proposed  specs/012-catalog/spec.md:3  Permit 120 items.
  Existing  docs/contracts/catalog.md:8  | items | Maximum 80 |
```

The same JSON is available through MCP and `--json`. Inspect
`conflict_check.status` separately from preflight risk and reference status.

| Status | Meaning |
|---|---|
| `potential_conflict` | A proposed quantity falls outside a documented bound or exceeds capacity. Review each entry in `potential_conflicts`. |
| `no_conflict_detected` | The supported comparisons found no violation. Other behavior can still conflict. |
| `not_assessed` | The detector found no comparable pair, for example when the only contract is a draft. |

`behavior_checked` means at least one comparison ran. Each finding includes
the proposed quantity, limit, unit, proposal locations and decision evidence.
Repeated statements of the same change can share one finding. Review all
conditions and exceptions on the cited lines before editing.

- `upper_bound` matches explicit integer limits by field or unit in prose or
  Markdown tables. In `When clients send 120 items, return 80 items`,
  the comparison uses 80. A condition alone supplies no result. If the same
  field has different limits in scope, the detector skips it. Matching words
  help rank citations only when the numeric limits agree.
- `lower_bound` checks explicit minimums. For example, `Accept 4 characters`
  against `Minimum 8 characters` yields `4 < 8`. The JSON field `operator`
  records the direction of each conflict. A proposed endpoint is compared
  with both bounds when available. For example, a request to return at
  least 120 items is incompatible with a maximum of 80. A length such as
  `Aceitar nomes com 6 caracteres` can also match an English limit in
  `characters`. Bytes and digits remain separate units.
- `capacity` multiplies the number of successful creations by the documented
  cost per item. For example, creating three workspaces with five credits
  available would require six credits if each workspace consumes two.

In the development checkout, `Return 3 dozen records` against `Maximum 35 records`
yields `3 × 12 = 36 > 35`. The same conversion works for `3 dúzias de`
followed by a unit. The decision must give the bound in base units.
The CLI and PR report show the calculation. In JSON, `proposed` is the
converted value. Each scaled citation in `proposal` keeps the original text
and a `conversion` object with `count` and `multiplier`.

The development checkout can add simultaneous display counts when a
decision ties them to one total. For example, a confirmed section says

```markdown
Render returns the total number of displayed tiles.
Both sections share a single board.
Maximum 30 tiles.
```

A proposal such as `When the board opens, the app shall display 12 tiles
in the tray and 19 tiles in the rack simultaneously.` yields
`12 + 19 = 31 > 30`. The JSON proposal records both counts and section
names in `parts` and the shared `resource`. The finding cites the maximum,
the total and the sharing statement. The English pattern requires
distinct sections, the same unit and an explicit shared resource.
A missing decision link or support split across sections leaves the
comparison open.

Other supported English outcomes include consecutive segments, minutes
plus seconds, equal-sized groups for one event, simultaneous deliveries
and fixed overhead. The proposal records the operands in `calculation`.
For example, `Reserve 3 full boxes of 20 tickets each for one session.`
can yield `3 × 20 = 60 > 50` when the decision establishes a single
session total, a shared area for all boxes and a 50-ticket maximum.
Conversions need a stated scale. Pooled balances for an operation such
as `issue` need its own pooling policy and an unqualified item cost.
Supporting statements and the limit must belong to the same section.

The following checks in the development checkout keep the inputs to each
calculation with the proposed outcome.

- For `WHEN a record is saved, the system SHALL retain it for 2 days.`,
  the checker looks for an hourly bound and an explicit equivalence such
  as `One day equals 24 hours.` in the same section of the same decision.
  With a minimum of 72 hours the comparison is `2 × 24 = 48 < 72`.
  The finding cites both lines. The proposal keeps `conversion.unit`,
  `count` and `multiplier`. Business days, conditional equivalences and
  missing or conflicting scales require review.
- For `Retain backups for 181 minutes.`, an hourly maximum of 3 and
  `One hour equals 60 minutes.` in the same section yield
  `181 > 180 (3 × 60)`. Converting the bound keeps the extra minute
  visible. The finding reports `minutes` and records the original hours
  and multiplier in `limit_conversion`. The explicit scale is required.
- For `After refunding 1 credit to a balance of 5 credits, create 4 lockers.`,
  the checker uses six available credits. At two per locker it reports
  `4 × 2 = 8 > 6 (5 + 1)`. The proposal keeps `balance.initial` and
  `balance.refund`. The refund, starting balance and creation must occur
  in that order in one statement. The balance and refund must use the
  unit of the documented cost. A conditional refund supplies no balance.
- For `After pooling 4 tokens and 3 tokens, create 3 boxes.`, the checker
  needs both `Each box consumes 3 tokens.` and `Token balances are pooled
  before any boxes are created.` in the same decision section. It reports
  `3 × 3 = 9 > 7 (4 + 3)`, cites both lines and keeps the two amounts in
  `pooled` on the proposal. Different units, conflicting pooling rules
  or a different item leave the comparison open.

The rules use a limited set of English and Portuguese phrases in extracted
requirements and expected outcomes. They skip removed OpenSpec requirements,
fenced examples and untrusted sources. Only indexed, current confirmed
contracts and accepted ADRs can supply constraints. Direct citations narrow
the comparison to the named decisions. Code, tests and known gaps remain
available as review context. Free-form language, exceptions, conditional
limits and other unit conversions require manual review. The checks are advisory
and leave the preflight score, confirmation policy and exit code unchanged.

In the development checkout, `spec validate --json` and the MCP tool
`validate_change_spec` return [coverage](pull-requests.md#read-the-coverage-report)
for each artifact in the feature. A file with no recognized quantity gets
`no_supported_quantity`. For a recognized quantity, `no_matching_constraint`
means the engine found no applicable limit and `ambiguous_constraint` means
it found competing limits. `unsupported_compound` marks a request with
multiple quantities that could not be combined safely, for example,
alternatives, different units or different times. Check the unit and
line in `gaps`. One compatible
comparison can coexist with an unchecked quantity in the same file. In that
case `behavior_checked` is true and `coverage.status` is `partial`.

For CI, [check the pull request](pull-requests.md) against the destination
branch. One command covers changed proposals, structural obligations and
changes to documented integer constants.

### Use MCP

1. List files with `search_docs(kind="change_spec")` or get excerpts with
   `fetch_hits(kind="change_spec", query="001-greeting")`. Use `repo` to
   narrow the results or `symbol="ExampleService.greet"` to find an exact
   citation. Hits include provider, scope, artifact and extraction counts.
2. Call `explain_index_path(path="specs/001-greeting/spec.md")` for the
   complete records. Inspect the original text with `get_chunk` or
   `get_doc_chunks`.
3. Call `validate_change_spec(path="specs/001-greeting/spec.md")`. Review
   the cited decisions and tests. Use `preflight_change` on any additional
   targets you identify.
4. After implementing an approved change, call `completion_check` with
   the paths actually changed and run the relevant tests.

Passing only the proposal path to preflight checks the file scope. The
result cannot establish that the proposed behavior complies with contracts.
Use `validate_change_spec` for the supported quantitative comparisons.

### After a merge

Use `spec suggest-promotions` when you need to check whether a merged
change should be reflected in a contract, ADR, gap register or ownership
record. This optional, read-only review uses local Git history. It never
contacts the hosting service, installs a hook, edits a file or changes trust.

For a pull request merged by a teammate in Bitbucket, update your local
checkout of the destination branch first. Use the resulting commit SHA from
that repository. For example, with a merge commit `a1b2c3d` in local history,
run the following commands from the workspace root.

```bash
contractmesh sync
contractmesh spec suggest-promotions specs/001-greeting/spec.md --merge a1b2c3d
```

Add `--json` for the same report as
`suggest_spec_promotions(path="specs/001-greeting/spec.md", merge="a1b2c3d")`.

| Integration | Commit selection |
|---|---|
| Merge commit at HEAD | Omit both flags to compare against the first parent. |
| Earlier merge | `--merge SHA` selects a reachable commit and compares against its first parent. |
| Squash | `--merge SHA` selects the resulting single commit. Git alone cannot verify the PR or its approval. |
| Fast-forward | `--base OLD_TIP --merge NEW_TIP` selects the range supplied by the reviewer. Omitting `--merge` uses HEAD as the end. |

Review `git.changed_implementation`, `git.changed_tests` and
`git.changed_knowledge` alongside the proposed outcomes and their lines.
Only indexed paths related to this feature are considered. A file change
alone cannot prove which behavior shipped. Tests are listed without running
them. The proposal retains `proposed` trust.

| Report status | How to use it |
|---|---|
| `review_required` | Inspect `suggestions`. Verify lasting behavior before editing a contract, superseding a decision, updating a cited gap or assigning an owner. |
| `needs_reconciliation` | Resolve the cited conflicts first. `review_actions` replaces promotion suggestions. |
| `no_matching_changes` | The integration did not change the referenced implementation files. Check the selected commit. |
| `incomplete_review` | Review pending references, skipped symbols or implementation files absent from the change. |
| `no_targets` / `no_suggestions` | There are no eligible outcomes or targets, or no further documentation actions were identified. |

Run this while the proposal is still active and indexed, before archiving
an OpenSpec change. Implementation targets must share a Git repository.
For nested repositories, choose the commit from the implementation repository.
Separate repositories containing proposal or decision sources are identified
by their own HEAD in `git.external_heads`. They are context outside that merge.
The indexed proposal, implementation and decision files must match their
selected Git snapshots byte for byte. If later edits changed them, use a
checkout at that revision and sync its index. The command has no apply mode.

### Extraction limits

- Spec Kit uses identified requirements such as `FR-001` and `NFR-001`,
  success criteria such as `SC-001`, and lists under acceptance headings.
- Kiro uses numbered requirement headings and acceptance lists. Numbered
  bugfix statements retain their section so a defect stays distinguishable
  from the desired outcome.
- OpenSpec delta specs retain the capability, operation, requirement and
  scenario steps. Removed requirements stay marked as removed. The collector
  never applies deltas to the baseline.
- Plans, designs, proposals and task lists contribute references. The
  extractor recognizes common relative file paths, Markdown file links,
  compound type names, qualified members, explicit calls and document IDs.
  A single word like `Online` stays an `identifier` because it could also be a
  label. Treat these values as unverified citations. Extraction never follows a link,
  reads a cited file or spends the documented anchor reserve.
- Extraction uses line-based patterns. It skips fenced examples, HTML
  comments and front matter. Free-form phrasing and wrapped statements
  may need manual review. Text chunks retain the original document content.

Proposal metadata cannot set an authoritative ID, owner, status, gap or
obligation. Ordinary searches exclude proposals, and symbol review,
crosslinks, drift and evolution are computed before proposals are added.
Trust changes require separate human review of durable project knowledge.

## Essential difference

> **Spec Kit drives the change. ContractMesh grounds the change.**

More precisely: Spec Kit (and similar SDD tools) structure how a proposed change
becomes an implementation. ContractMesh provides the independent trust and
provenance layer that grounds the change in existing engineering knowledge and
repository evidence — regardless of which tool authored the proposal.

| Dimension | Spec Kit / SDD | ContractMesh |
|---|---|---|
| Primary product | Spec-driven development workflow | Knowledge and retrieval layer |
| Input | Intention for a feature or change | Proposed changes, existing knowledge and repository evidence |
| Process | Constitution → spec → plan → tasks → implementation → converge | Ingest → classify → index → retrieve → impact / drift |
| Canonical artifacts | Workflow-owned (constitution, spec, plan, tasks, contracts/) | Heterogeneous sources — explicit and inferred |
| Permanent rules | Constitution, presets, living specs | Contracts, ADRs, gaps, owners, boundaries |
| Typed trust | Not the primary axis | Central to the model |
| Provenance | Traceability among SDD artifacts | Uniform provenance across knowledge, code, OpenAPI, graph, and other sources |
| Inferred evidence | Agents inspect code and context | Evidence is explicitly separated from confirmed knowledge |
| Runtime retrieval | Commands, skills, and agent prompts | Dedicated MCP tools |
| Scope security | Workflow files and integrations | Central allowlist-first, fail-closed policy |
| Cross-repo | Extensible | Native to the workspace thesis |
| Goal | Drive the change | Inform and constrain any agent or workflow |

Public formulations that remain safe:

- Specs describe the proposed change. ContractMesh grounds it in existing
  engineering knowledge and evidence.
- Spec-driven tools may encode project principles, feature requirements, plans,
  and organizational constraints. ContractMesh complements them by retrieving
  heterogeneous engineering knowledge and repository evidence through a shared
  trust and provenance model.
- ContractMesh does not replace the constitution, specification, planning,
  tasking, or implementation workflow of tools such as Spec Kit.

Avoid formulations that claim SDD only manages transient feature specs, or that
SDD does not model persistent constraints. Spec Kit already covers constitutions,
living specs, presets, and related mechanisms.

Prefer not to lean solely on “retrieves what the change must not violate” —
constitution and presets already express non-negotiable rules inside the SDD
process. The sharper claim is grounding via trust, provenance, and source-neutral
retrieval.

## Why the distinction matters

The durable differentiator is **authoring workflow versus independent knowledge
layer**, not “spec versus rule.”

Spec Kit tends to control artifacts created inside its process. ContractMesh can
remain neutral to origin:

- Spec Kit / Kiro / OpenSpec specs
- existing ADRs
- hand-written contracts
- known gaps
- OpenAPI
- tests
- structural graphs
- Git history
- code-derived evidence

Everything may enter; nothing gains authority merely because a popular workflow
created it.

Trust is the separation that matters most. ContractMesh answers:

- Where did this claim come from?
- Was it proposed by an agent or confirmed by a human?
- Did it replace a prior decision?
- What scope does it cover (service vs organization)?
- Does it conflict with a confirmed contract?
- Is it only evidence inferred from the implementation?

Example proposal: “Administrators can permanently delete users” with
`DELETE /users/{id}`.

Before implementation, ContractMesh may already surface:

- a **confirmed contract** that users are never physically removed for audit;
- an **accepted ADR** requiring soft delete and preserved identity IDs;
- a **known risk** that billing still queries deactivated users;
- an **ownership boundary** requiring Platform Security review for identity lifecycle changes.

An SDD plan can be internally consistent and still contradict confirmed knowledge
elsewhere in the workspace. Spec-driven organizes the new intention. ContractMesh
confronts that intention with typed existing decisions, risks, and evidence.

ContractMesh must **not** be positioned as “a place where agents read specs” or
as a competitor to produce the best `spec.md`. Spec Kit, Kiro, and IDEs already
own that authoring surface.

The durable differentiator is:

> ContractMesh determines which knowledge has authority, where it came from,
> what scope it covers, and how it relates to structural evidence.

Organizational knowledge should remain usable by any agent — not owned by
Copilot, Cursor, Kiro, or Spec Kit alone.

## Ideal flow together

```text
Spec-driven workflow (e.g. Spec Kit)
  constitution / specify / plan
        │
        ▼
ContractMesh grounding
  │  validate_change_spec on a proposal artifact
  │  resolve references and run preflight on indexed targets
  │  review potential conflicts with explicit limits
  │
  ├── confirmed contracts
  ├── accepted ADRs
  ├── known risks
  ├── owners and boundaries
  ├── cross-repo impact
  └── inferred repository evidence
        │
        ▼
tasks / implement / converge
        │
        ▼
ContractMesh completion_check (available)
  verify change vs contract obligations before "done"
        │
        ▼
ContractMesh impact / drift review
        │
        ▼
Human reviews suggest_spec_promotions after merge
(durable contracts / ADRs / gaps / ownership only)
```

Useful mental model:

- **spec workspace** — what is being proposed (`proposed` when indexed);
- **confirmed knowledge** — what has already been accepted;
- **obligations** — what must be verifiable before the agent marks the change done;
- **evidence layer** — what the repository indicates;
- **promotion** — human action that makes durable knowledge authoritative.

## Related docs

- [Trust model](trust-model.md)
- [Contracts-first design](contracts-first.md)
- [Contract obligations model](obligations-model.md)
- [Design principles](design-principles.md)
- [Roadmap](../ROADMAP.md)
