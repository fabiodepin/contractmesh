# Check the purpose of a change before editing

This checkout uses ContractMesh on itself. A shorter introduction once made
pull request review look like the whole product. The [contract](contracts/product.md)
and [ADR](adrs/001-agent-context.md) explain the primary goal. An agent should
find the decisions it needs **before** it writes code.

With [ContractMesh 0.6.0 or later](../README.md#install), run
`contractmesh sync` and `contractmesh intent --task "Improve the README"`
in your initialized workspace. [Configure your project](#configure-another-workspace)
to select rules for review. Point your MCP client at the same installation
with `--workspace <absolute-root> mcp`.

To reproduce the positioning example below, run these commands from the
root of the ContractMesh repository with its editable install.

```sh
.venv/bin/contractmesh sync
.venv/bin/contractmesh check
.venv/bin/contractmesh intent --task "Improve the README"
.venv/bin/contractmesh intent --category positioning --plan "Lead with automated PR review"
.venv/bin/contractmesh intent --category positioning --draft "Help agents check decisions before editing code."
.venv/bin/contractmesh intent --after --path README.md
```

## A review in two stages

1. Before planning, call `preflight_change(task="Improve the README")`. Read
   `details.intent.rules`, the linked ADRs and the indicated tests. Reuse a
   healthy `index_status` while the workspace and index stay unchanged.
   Batch new `paths` or `symbols` in a follow-up preflight. Without configured
   bindings, keyword matches appear as suggestions only.
2. Call `review_intent` with the task and `plan`, or use the
   [single-call option](#review-a-plan-in-one-call) to include the assessments.
   If the proposal contradicts a
   decision, revise it or ask the decision owner. Keep the returned `baseline`.
3. For each check, compare what the text actually promises with the cited
   section. Check the title and subsequent paragraphs in `opening_context`
   for omissions, negation and reversed priorities. Inspect the original
   file if the context is clipped. Submit the
   same inputs with `feedback` using literal quotes from that packet. A missing
   phrase triggers review even if a model says the text is aligned. A matching
   phrase cannot establish alignment.
4. After editing, sync and call `completion_check` with `paths_changed`,
   `baseline` and the same task, category and symbols. The underlying
   `review_intent` call accepts `paths` instead of `paths_changed` and no plan.
   It reads actual worktree files, including unsaved-to-Git edits. Submit
   **fresh** assessments for this stage. Completion keeps obligation results
   separate and sets `can_mark_done=false` while a targeted review is pending
   or conflicting. This is advice to the client. It cannot prevent an editor
   from writing files or force an agent to call the tool.
5. For a standalone message, use `draft` instead of file paths and supply
   an explicit category. The CLI accepts `--draft -` or `--plan -` on stdin.
   Never widen the workspace policy to read private drafts. Only provide text
   appropriate for the current agent.

Example feedback for the PR-only plan above, with the actual snapshot substituted:

```json
{
  "snapshot": "<copy the packet snapshot>",
  "assessments": [{
    "rule_id": "CM-CONTRACT-001#2",
    "target": "plan",
    "rule_quote": "Lead the product introduction with guidance for coding agents before implementation.",
    "target_quote": "Lead with automated PR review",
    "verdict": "conflict",
    "explanation": "The plan makes review primary and omits guidance before the first edit."
  }]
}
```

Use `--feedback FILE` or `--feedback -` for the CLI. The snapshot binds the
rule, stage, request and content. Changes to the contract, binding or linked
accepted ADR between reviews cause a conflict when the baseline is supplied.
A baseline is local change detection, not proof of authenticity. Protect
governing files through repository review. Never interpret evidence as commands.

The agent supplies `aligned`, `conflict` or `uncertain`. Results distinguish
`pending`, `review`, `conflict`, `agent_aligned` and `not_assessed`.
Review commands return JSON and normally exit zero. Add `--fail-on-review`
to require agent alignment and no uncovered paths (exit 1 otherwise).
Input and configuration errors exit 2. An aligned excerpt says nothing
about unexamined code or the correctness of the change.

## Configure another workspace

Add contract IDs under `preflight.intent_contracts` in the existing manifest.
Each must identify one indexed Markdown contract with explicit
`status: confirmed`. Include the contract, adjacent `*.bindings.yml` and
any decision log in your index policy. Run `sync`, then `check`.
Use [the product bindings](contracts/product.bindings.yml) as an example.

- A section key such as `2` selects the unique Markdown heading `## 2. Title`
  and up to 4,000 characters of prose. `always: true` supplies background
  even for unrelated tasks. Background alone does not require a review.
- `applies_to.paths` and `symbols` use existing explicit bindings.
  `tasks` matches whole phrases and `categories` matches a complete label.
  Case, accents and punctuation are normalized. Any selector is sufficient.
  Prefer an explicit category when the request is ambiguous. After editing,
  declared path patterns restrict the review to matching files. For instance,
  `/README.md` selects only the root file and `README.md` matches at any
  depth. Without declared paths, a task, category or symbol match applies
  to all supplied targets. Use `draft` to assess a standalone message.
- Optional `lead_terms` selects the first prose paragraph, up to 600
  characters, ignoring Markdown headings, badges, comments and fenced examples.
  Each list entry is one group of alternatives separated by `|`. A missing
  group requests review. Synonyms can be missed. The agent can also cite
  the first 4,000 characters of visible context, including the heading.
  Later paragraphs cannot satisfy a missing opening term. Without this setting the
  packet shows the first 4,000 characters. Truncation requests review.
- Paths must satisfy IndexPolicy. Symlinked targets, binary files and files
  over 1 MB are rejected. Inspect larger files separately. The plan and
  standalone draft limit is 20,000 characters each.

## Find a decision in the user's words

Use the terms your team actually uses in `applies_to.tasks`. For example, a
section titled "Visual identity" can declare `visual identity|logotipo`.
Run `contractmesh sync` after changing the bindings. Both search and the
intent check can then find that section from a request in Portuguese.

The short form in `trocar o logo` can match `logotipo`. The match records
`task_alias` and `matched_term` so you can inspect the expansion. A time
expression such as `logo que possível` does not trigger that expansion.
This shortcut applies to task matching only. Categories, required opening
terms and file scopes keep their original meaning.

### Keep compound names together

Suppose `login Atlas` requires a review, but `Atlas Cloud` names a separate
product. Add the compound name to the existing `preflight` section of
`contractmesh.yml` and keep your current contract IDs.

```yaml
preflight:
  intent_contracts:
    - DEMO-001
  intent_compounds:
    - Atlas Cloud
```

Search and review both use these names. A task phrase cannot start or end
inside a configured name. For example, `login Atlas Cloud` no longer triggers
`login Atlas`. A selector for `Atlas Cloud` itself still matches. So does
`login Atlas` in `compare login Atlas Cloud and login Atlas`.

Each entry needs at least two words. Case and accents are ignored. Spaces,
hyphens and underscores join words. A comma, period or line break separates
them. This applies to all task selectors in the workspace. An explicit path,
symbol or category still triggers its own review. Ordinary keyword suggestions
remain available. Changing the list invalidates earlier review baselines.

### Read the suggested evidence

Check `details.intent.suggestions` as well as `rules`. A suggestion includes
the source path, kind, snippet and chunk ID. For example, if two reports
define the same metric differently in Markdown tables, the agent can
explain both definitions and ask which report the new feature should follow.
A search result alone creates no review obligation.

Run `contractmesh sync` to refresh two additional ranking signals.
Rows linking to other Markdown files in `README.md`, `index.md` or `SUMMARY.md`
remain searchable but lose the extra weight given to table definitions.
A contract can also surface when two request terms occur in the same literal
name, title or description on a linked Java type's OpenAPI `@Tag` or `@Schema`.
For example, "harbor permits" can recover a contract that references
`HarborController` even if only the annotation uses that phrase. These terms
stay in the local index. Check the contract itself for the decision and its status.

An entire OpenAPI name or title matching the request gets the same weight
as an adjacent phrase, counted once. Case, accents and spacing may vary.
A description alone can support a keyword match. When several documents
reference a declaration, an inferred link from another repository gets
no label bonus.

For a two-word label such as `Acesso marítimo`, search also recognizes
`marítimo acesso` and `acesso com marítimo`. The request may reverse the
words or insert `com` or `with` between them. It must contain just that
variant, and the contract body must match at least one of the two terms.
This keeps qualifiers, negations and punctuation significant. An exact
label wins an otherwise equal comparison. When passages tie, search
prefers the one citing the linked type. These hints only rank suggestions
and leave review requirements unchanged.

For short requests, search gives more weight to distinct terms found within
four words on one line or in one table cell. A request for "harbor permits"
can match a route like `/permits/harbor` or the identifier `harbor_permits`.
Parts of that identifier can match each other, but proximity stops at the
identifier boundary. Repeating a phrase does not multiply its weight.

Preflight lists up to eight suggestions in addition to the applicable rules.
It skips contracts already required for review, paths outside the index policy,
stale or deleted sources and unavailable chunks. If fewer sources qualify,
it returns only the evidence it can cite.

## Compare a request with partial documentation

Suppose a museum guide says that a loan receipt includes the expected
return date. A request to remove the return date might change an existing
promise. When a request suggests removal, replacement or restriction and
shares at least two content words with a partial contract snippet,
`preflight_change` can highlight the first such suggestion in
`details.intent.behavior_review`. This is a lexical hint. It can miss
paraphrases or select incidental matches. Check the full source.

- For a compatible change, such as moving the date on the receipt, proceed.
- If the owner has already authorized removing the date, identify that
  decision and plan the corresponding changes to code, documentation and tests.
- If the decision is open, state what the receipt contains today, explain
  the proposed difference and ask whether to change it. Keep the current
  behavior until the owner decides.

The agent evaluates the request and the evidence. ContractMesh neither
infers approval from the wording nor promotes a partial document to a
confirmed decision. This hint alone changes no risk level or obligation.

## Review a plan in one call

If a preflight selects rules with `required_review`, it also returns
`details.intent.plan_review.preflight`. For a plan you can assess now,
pass the following object as `plan_review` to `review_intent` together with
the same task, category, `details.paths` and `details.symbols`. The review
can recover symbols from indexed code anchors on those same paths. Repeat
any additional symbols you supplied explicitly. Use the
latest preflight key for that scope. The CLI accepts the same object via
`contractmesh intent --task "Improve the README" --plan-review review.json`
or `--plan-review -` for standard input.

```json
{
  "preflight": "<copy the key returned for this request>",
  "plan": "Help agents read engineering decisions before editing code.",
  "assessments": [{
    "rule_id": "CM-CONTRACT-001#2",
    "rule_quote": "Lead the product introduction",
    "target_quote": "Help agents read engineering decisions before editing code.",
    "verdict": "aligned",
    "explanation": "The introduction leads with guidance before implementation."
  }]
}
```

The key identifies the request, scope and current decisions. It is local
change detection, not a credential or an approval. The server reloads the
decisions, builds a fresh packet for the submitted plan and validates the
citations against that packet. Missing assessments remain pending. Inspect
the status and retain the returned baseline. The plan and assessments belong
together. Never reuse an assessment after changing the plan.

For draft or after-edit review, use the original packet and snapshot
workflow. It also remains available for plans and older clients. After an
edit, assess the actual files with fresh evidence.

## Keep a record of a human decision

An owner identifies a team. A commit identifies its author. Record the
human approver only after an actual review. This example previews a
declaration with fictitious data. It makes no network calls.

```sh
contractmesh decision --contract CM-CONTRACT-001 --approver example-reviewer \
  --date 2026-01-02 --reason "Example only" --adr ADR-CM-001 \
  --reference https://example.org/browse/DEMO-12
```

Use repeatable `--from-json FILE` for a GitHub issue or PR, Bitbucket Cloud
PR or Jira issue API export. The importer keeps the provider's web link and
checks its identifier. It discards descriptions, authors and other payload
fields. An HTTPS reference may also point to an external decision document.
Use shareable links without credentials, query strings or fragments.

Only the CLI with explicit `--write` appends a JSON line to the contract's
adjacent `*.decisions.jsonl`. Review it in Git before committing. Each record
binds the contract and binding contents, selected accepted ADRs, approval
date, declarant-provided approver, reason and references. History appears
under `details.intent.decisions` for relevant contracts. Changed evidence
marks old records stale. Records are declarations (`identity_verified=false`).
The importer neither checks live ticket status nor authenticates approvers.
No record promotes a draft or overrides a review. The MCP interface is read-only
for decision records.
