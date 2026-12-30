# Retrieval model

ContractMesh retrieval is designed to be inspectable.

```text
question
-> contract / architecture / integration / known gap
-> related code anchors
-> chunks
-> cited sources
```

## MCP Flow

1. `index_status` checks whether the index exists, is stale or is missing
   chunks.
2. `fetch_hits` is the primary retrieval call. It returns hit metadata, chunk
   text and related anchors.
3. `impact_analysis` gathers contracts, anchors, tests and gaps before a rule
   change.
4. `related_tests` finds tests connected to a behavior query or code symbol.
5. `get_chunk` and `get_doc_chunks` deepen retrieval when a response is
   truncated.
6. `search_docs` is for broad exploration or symbol-only lookup.
7. Direct code reads are reserved for cases where indexed context is not enough.

MCP is only the exposure protocol. The product is the knowledge layer that the
MCP tools expose.

## Searching text and tables

Run `contractmesh sync` to refresh an older index. The local index keeps
distinct words from visible Markdown prose and tables, plus task phrases
from configured, confirmed contracts. These search terms stay out of the
shared manifest. Fenced examples, HTML comments and front matter do not
contribute body terms. Explicit symbol and gap lookups keep their own
matching rules. Change proposals still require `kind="change_spec"`.

Body matches use whole words, ignoring case and accents. A table's first
column gets extra weight because it often names the item defined in that
row. A configured task phrase also favors the matching contract section.
Use `search_docs` to inspect the snippet and `fetch_hits` to read the
corresponding chunk. When a match falls beyond the character budget,
`fetch_hits` can return a truncated excerpt starting at a nonzero character
`offset` in that chunk. Use `get_chunk` with the same ID for more context.

These matches help locate evidence. Only the configured decision workflow
can require a review. See [task vocabulary and suggestions](intent.md#find-a-decision-in-the-users-words).

## Chunk integrity

Each document, code anchor and test anchor has a JSONL file under
`.contractmesh/index/chunks/`. The filename is the SHA-256 digest of the
full, case-sensitive document ID. Public document and chunk IDs stay the same.
Repeated declarations of the same symbol in one file share a public anchor ID.
The index keeps the last definition for that ID and counts it once.
Retrieval checks each row's document ID, numbered
chunk ID and the expected number of rows before returning any text from the file.

`index_status()` reports `chunk_path_collisions` even if both paths exist.
`index_status(deep=true)` also reads the files and reports
`invalid_chunk_files_count` (null when unchecked). A collision or invalid
file sets `recommend_rebuild`. Run `contractmesh sync --force`, then
`contractmesh check` to verify the rebuilt index.

## Why Not Just Vector RAG?

Vector retrieval starts with similarity. ContractMesh starts with intent:
contracts, architecture, ownership boundaries, code anchors, known gaps and
source provenance.

Embeddings can help recall, especially for fuzzy discovery, but they are not a
primary trust signal. The default path should remain deterministic, inspectable,
and explainable.

## Source Provenance

Agent answers should report:

- docs/contracts consulted;
- code anchors surfaced by retrieval;
- direct code reads, if any.

This is the core reliability improvement: the user can audit the path from
question to answer.

## Retrieval regression tests

Retrieval behavior is protected by tests that assert expected top results for
important queries. These tests are intentionally simple because the goal is to
make ranking drift obvious.

Maintainers can run the golden query suite with:

```bash
python3 -m unittest scripts.lib.test_mcp_golden_queries
```

See [Local development](dev-local.md) for the full contributor workflow.

## Resolving documented symbols

The indexer first collects the usual code and test anchors. If a document
mentions a missing symbol, a second pass looks for declarations in eligible Java,
TypeScript, TSX, Vue, PHP and Go files. This includes Java annotation types, React components
and local route guards. The pass respects the workspace
index policy, skips tests and symlinks, and uses remaining capacity per
repository. It checks explicit references before inferred names. Existing
anchors keep their slots.

When `index.documented_anchor_reserve_per_repo` is positive, a reference can
use an extra slot after the target repository reaches its base cap. A local
reference can also bring back a curated anchor dropped by that cap, such as
a Go function, a TypeScript type or a test. Recovered tests stay in
`test_anchors`. Labels, negations and unresolved ties cannot spend the reserve.
The indexer evaluates all eligible candidates before checking available space.
When the reserve runs out, matching references remain pending with reason
`capacity`.

`contractmesh status` lists repositories that used extra slots. MCP
`index_status` and the manifest's `build_stats` expose the counts in
`documented_anchor_reserve_used`. The manifest marks each such anchor with
`uses_reserve: true`. The `code_anchors_truncated` counts describe the initial
ranking, before recovery.

The second pass prefers a declaration in the document's repository and
otherwise looks across repositories. Multiple candidates in the selected
scope require evidence specific to the document. The extractor uses declaration patterns, so a name
match is evidence to review. It does not establish runtime behavior.

### Document-specific declarations

When the usual collectors miss a name, the following additional matches
apply only to the referencing document. They reuse existing anchors where
possible and never publish a new global alias.

- In Java, `Request.Body` requires a direct nested type of `Request`. A
  local class inside a method does not qualify.
- In Go, `Job.Key` requires a field directly on `Job`. A standalone exported
  package constant or a generic struct can also match by exact name. Two
  packages defining `Result[T any]` leave `Result` ambiguous.
- In TypeScript, top-level classes and exported types are eligible. A
  non-exported type or interface also needs a use in the same source file.
  When the document mentions `OrdersService.submit`, the class must declare
  `submit`. A method on another class cannot supply that evidence.
- A module reference such as “`openSearch` from `SearchUtils.ts`” links
  to the named function export. A reference to `SearchStore` alongside
  `runSearch` can link to `useSearchStore` if its `defineStore` actions
  declare that method. Both names must appear in inline code on the same
  line. The file stem alone cannot select an export.
- A [local Vue component](vue-anchor-coverage.md#local-component-references)
  needs both an import and a matching template tag.

These matches stay in the document's repository by default. A Vue component,
TypeScript class method or exported TypeScript interface can cross repositories when every relevant line
identifies the same repository in bold or inline code, for example
“**web:** `OrdersService.submit`”. Conflicting scopes, an unverified
method, or a tie leave the reference open.

For an inferred interface mention without a local candidate, a contract can
also identify the consumer in a Markdown heading such as `## Consumer (web)`
or `## Fluxo consumidor (web)`. This requires a contract with the same file
stem in the consumer repository and an interface in the corresponding
module directory. For example, `api/docs/contracts/chart.md` can cite
`Reading` from `web/src/chart/point.ts` when the index also includes
`web/docs/contracts/chart.md`. A list such as “`Reading` + optional
`scale` / `unit`” requires both direct properties on the interface.
The declaration link records the consumer type referenced by this contract.
It does not establish which service implements the API. Supplemental links
use the consumer's anchor budget and remain scoped to that document.

Run `contractmesh sync --force` after upgrading, then `contractmesh status`.
The MCP tool `index_status` exposes `unresolved_symbols` with three lists:

- `explicit` contains unresolved names from `related_anchors`.
- `inferred_only` contains remaining unresolved names extracted from text.
- `ambiguous` is a subset of the first two groups, counted once in the total.

Only explicit unresolved names generate `anchor_unresolved` findings. The existing
unique counter still counts repository and symbol pairs across both groups.
The total counter counts each name once per source document. Inspect
`symbol_diagnostics` on a document in the manifest for its origin, reason
and candidate paths when available. Use `contractmesh index --explain PATH`
to see which symbols the last build discovered through document references.

### Context before linking

A shared name can have different meanings across documents, or even on
one line. Consider this contract.

```markdown
The email field placeholder is `Login`.
There is **no** `SecurityPage`.
With no `SessionContext` on the request, the resolver falls back to UTC.
The toolbar label is `Preview`. Render `Preview` in the content area.
```

ContractMesh checks each mention before linking an inferred name. It
recognizes nearby cues for UI labels, stated absences, design comparisons,
headers, configuration and literal values. The rules recognize common
English phrases and selected Portuguese phrases such as `não existe` and
`rótulo`. They cannot establish the meaning of arbitrary prose.

- A global import or component named `Login` cannot turn this placeholder
  into an implementation link.
- An eligible declaration of `SecurityPage` triggers a review warning.
  With drift enabled the finding is `declared_absence`. A same-name test
  or a `ServiceImpl` fallback alone cannot trigger that warning. Check
  whether the declaration is relevant to the scope of the statement.
- The request can lack a `SessionContext` even when the class exists.
  Naming the request or session directly, or describing a fallback in
  the same clause, keeps the reference eligible for linking. The same
  applies to “Sem `SessionContext` de usuário, a rotina
  usa o valor padrão.” An explicit removal still triggers the absence check.
- The second mention of `Preview` keeps normal resolution eligible. An
  explicit `related_anchors` entry or a `symbol_bindings` selection also
  preserves the normal checks, including diagnostics for stale bindings.

The subject and scope of a removal matter. When an eligible declaration
of `AuditService` exists, these examples illustrate the distinction.

| Document text | Result for the inferred mention |
|---|---|
| The class `AuditService` no longer exists. | Possible contradiction |
| There is no implementation of `AuditService` in this repository. | Possible contradiction |
| O projeto não declara `AuditService`. | Possible contradiction |
| `AuditService` já foi removido do código. | Possible contradiction |
| The registry entry for `AuditService` has been deleted. | Eligible for linking |
| We have not removed `AuditService`. | Eligible for linking |
| `AuditService` será removido após a migração. | Eligible for linking |
| Se `AuditService` não existe, use o padrão. | Eligible for linking |

ContractMesh 0.5.0 checks direct TypeScript exports by name or
as default, and distinguishes top-level from nested Java classes. A
known symbol can remain linked with an `unverified_claim` diagnostic
when its export form or nesting cannot be established. A qualified
removal such as “The class `AuditService` is no longer defined in
src/AuditService.java.” requires a declaration at that path. A Portuguese
two-item statement with `apenas` or `somente` must name the other item
unambiguously to imply the class is absent.

ContractMesh also recognizes local scope in English and Portuguese.
Suppose the current repository has a single indexed declaration of
`Parcel`, a Go struct.

| Document text | Result |
|---|---|
| The type `Parcel` has been removed from this package. | Possible contradiction |
| A definição de `Parcel` não existe mais neste pacote. | Possible contradiction |
| This module no longer declares `Parcel`. | Possible contradiction |
| There is no function called `Parcel` in this package. | Eligible for linking |
| O módulo já não contém a classe `Parcel`. | Eligible for linking |

For a class, the last example would raise a possible contradiction.
The index records `declaration_kind` when the collector identifies the
syntax. Ranking labels such as `service` and `ts_store` cannot establish
whether a name denotes a class, interface or function. A claim about a
generic type can match a struct, class, interface, type alias, enum,
record or trait. A claim about a specific kind needs that kind of
declaration. When a name has several declarations, only compatible ones
can supply evidence for a warning.

For “this module” or “this package”, ContractMesh requires a single exact
candidate in the document's repository with a known declaration kind.
That is a heuristic. Review whether the document actually describes that
module. An anchor inferred only from a filename, a match in another
repository or competing declarations cannot establish a local contradiction.

An explicit source path narrows the check. Suppose `RefundService` is
declared in `src/main/java/billing/RefundService.java`.

| Document text | Result |
|---|---|
| The class `RefundService` is absent from RefundService.java. | Possible contradiction |
| No declaration of `RefundService` exists under `src/main/java`. | Possible contradiction |
| Não há `RefundService` em `src/test/java`. | Eligible for linking |
| The class `RefundService` is absent from legacy.java. | Eligible for linking |

Paths use forward slashes and are relative to the repository containing
the document. Directory checks compare complete, case-sensitive path
components. A bare source filename must identify one file among the
indexed candidates for that symbol. Prefix it with `./` to specify a file
at the repository root. A symbol embedded in the qualifying path does
not count as a second reference. A separate ordinary mention still does.

The check compares known declarations only. It never opens a path from
prose, expands wildcards or follows `..`. A link outside the named path
cannot establish that the file exists or that the absence claim is true.

### Scoped absence claims

ContractMesh 0.5.0 recognizes `is missing`, `está ausente` and
`não está mais definido` or `definida` when the subject names a declaration
and the claim specifies a code location. For example, if `src/ui/ClockView.ts`
declares a class with a `start` method, the following distinctions apply.

| Document text | Result |
|---|---|
| The declaration of `ClockView` is missing from `src/ui/ClockView.ts`. | Possible contradiction |
| A definição de `ClockView` está ausente em `src/ui`. | Possible contradiction |
| A classe `ClockView` não está mais definida neste módulo. | Possible contradiction |
| O método stop da classe `ClockView` não está mais definido neste módulo. | Eligible for linking |
| The class `ClockView` is missing from this module. It was restored. | Eligible for linking |

For a named Go package, the index reads the `package` clause from eligible
source files and records `go_package` on the declaration. For example,
`internal/v2/types.go` might declare `package orders` and `type Parcel struct{}`.
The claim “The struct `Parcel` no longer exists in package orders” conflicts
with that declaration. A claim about package `v2`, package `Orders` or an
interface of the same name supplies no such evidence. Package names are
case-sensitive. Comments, string literals and directory names cannot establish
the package. Competing declarations or a missing package clause prevent
a warning based on a named package.

### Removals, restorations and corrections

ContractMesh compares the document's statement about the current state
with the indexed declaration. Suppose the repository still defines
`ArchiveService` as a class.

| Document text | Result |
|---|---|
| `ArchiveService` was removed in March. | Eligible for linking |
| `ArchiveService` was removed in March and is still missing today. | Possible contradiction |
| `ArchiveService` was removed in v2, but was restored in v3. | Eligible for linking |
| `ArchiveService` was removed. It was restored in June. | Eligible for linking |
| `ArchiveService` was removed. It may be restored next month. | Possible contradiction |
| A afirmação de que `ArchiveService` ainda existe estava incorreta. A classe foi removida. | Possible contradiction |

A retraction needs an explicit conclusion to establish absence. A
planned or hypothetical restoration cannot cancel a removal. A bare
removal or a removal tied to a version still triggers the existing
absence check when no qualifying update follows.

These rules recognize selected English and Portuguese phrases in the
next clause or sentence, within 256 characters of the symbol. They allow
one soft line break. A paragraph break or a different named subject ends
the association. When an absence spans two lines, the diagnostic cites
both. Review longer histories manually. This check reads the document
and the current index without reconstructing events from Git.

### Compound absence claims

ContractMesh 0.5.0 checks a small set of English and Portuguese
statements with multiple clauses. A warning requires a unique matching
declaration in the document's repository. An explicit declaration kind
must agree with the indexed kind. An independent ordinary mention keeps
the symbol eligible for linking.

Suppose `orders.go` declares `Order` in a Go package and the repository
also defines the class `OrderView`.

| Document text | Result |
|---|---|
| Outside `legacy.go`, no file in this package declares `Order`. | Possible contradiction |
| Outside `orders.go`, no file in this package declares `Order`. | Eligible for linking |
| Neither OldView nor `OrderView` is defined in this module. | Possible contradiction |
| The ticket said «`OrderView` was deleted». | Eligible for linking |
| The ticket said «`OrderView` was deleted». Verification: correct, it is absent. | Possible contradiction |
| A classe `OrderView` voltou em abril, mas foi removida em maio e continua ausente. | Possible contradiction |
| It is false that `OrderView` still exists in this codebase. | Possible contradiction |
| It is false that `OrderView` has been removed from this codebase. | Eligible for linking |

File exceptions accept one literal Go filename and require an indexed
package clause. Joint denials need two identifiers sharing a declaration
predicate and a code location. A quoted removal needs both confirmation
and a statement of current absence. The verdict can follow on the next
line. A two-event history needs a single subject and an explicit final
state. Review longer histories manually.

### Ordinal references

A short review or comparison can introduce two subjects, followed by
a statement that one is absent from a code location. Both subjects count
in reading order, even when only one names an indexed declaration.

| Document text | Result if both classes exist |
|---|---|
| Revisei a classe `OrderView` e a fila local. A primeira não existe neste módulo. | Possible contradiction for `OrderView` |
| Revisei a classe `OrderView` e a fila local. A segunda não existe neste módulo. | The queue is the second subject. `OrderView` stays linked. |
| We compared the class `OrderView` and the class `ItemView`. The latter is missing from this module. | Possible contradiction for `ItemView`. `OrderView` stays linked. |

ContractMesh 0.5.0 recognizes `primeiro` and `segundo` with
Portuguese gender agreement, and `first`, `second`, `former` and `latter`
in English. The selected subject must name a declaration and its kind.
A warning requires a unique matching declaration in the same repository.
Otherwise the ordinal alone leaves ordinary resolution in place. Explicit
anchors and independent references retain their precedence.

Keep the two sentences together, with the denial at the end of the
paragraph. A single line break between sentences is allowed and both
lines appear in the evidence. Questions, qualifications, additional
subjects, ambiguous pronouns and later corrections require manual review.

Run `contractmesh sync` after updating. The first sync refreshes an older
index even if no workspace files changed.

Most cues use bounded text on the same line. Bold markers around a
negation, as in **não** existe `LegacyPage`, preserve the negation. A
removal status in the next table cell can describe the preceding name.
A short slash-separated list can also continue on the next line.

```text
Use `Drawer`. Old steps `ChoosePage` / `EditPage` /
  `ReviewPage` are removed.
```

Only the three steps share the removal statement. The scan looks ahead
up to 256 characters and six additional inline names for this pattern.
A blank line or intervening prose ends the list.

Protocol evidence uses the current table cell. Examples include a proxy
rewriting `Host` / `Origin`, an email thread matching `In-Reply-To` /
`References`, and `HttpOnly` as a cookie option. A shorthand reference
such as “routing by `Host`” needs a documented HTTP route using that cue
in the same document. Each mention still needs its own context. An
ordinary reference to a component named `Host` keeps resolution eligible
even if another occurrence describes a header. When all occurrences
identify a header, that interpretation takes precedence over unrelated
fields in other repositories.

An inline list such as Dropdown `All` / `Available` / `Busy` supplies
UI labels when each option is a single title-cased word. A column filter
with a colon can introduce the same list. A lone name, qualified method
or list of mixed-case component identifiers stays eligible for code lookup.

In a Markdown troubleshooting table headed `Symptom` or `Sintoma`, a
first cell like WS `Closed` at `/events` describes an observed value.
ContractMesh reports the word as a literal. The same name in a method
call or an implementation table remains a potential code reference.
These cues apply to individual occurrences, even if another repository
declares a field or method with the same spelling.

An ignored sentinel, a comparison with a legacy status, or an environment
name repeated as a path segment can establish a literal. For example,
`item.status` = `Active` describes a value. In a different contract,
“**Não** entra `Active` (campo inexistente na UI)” describes an absent
field. A style comparison such as “estilos em `panel.css` (espelho de
`EmptyPanel`)” describes a visual reference. Each document keeps its
own interpretation.

When all mentions are contextual, the reference normally stays in the
diagnostic totals with `reason: context_only`. It creates no code or test link, does
not consume supplemental anchor capacity and cannot cause reverse links
in `impact_analysis`. A curated anchor remains independently searchable.
Use `contractmesh doctor --symbols --json` to inspect `contexts`. Entries
include the category, line and column of each occurrence for names with a
contextual cue. The manifest stores these under `symbol_mentions`. Locations
start at one, including the opening backtick for inline code.

For an external Go `os` call with several eligible source files, a nearby
inline command or path can identify a unique filename stem. For example,
`queue-clean` near `RemoveAll` can select `queue.go` as evidence. If the
match is inconclusive, the report gives the number of eligible files.
This is advisory evidence and never creates a code link.

### Resolving ties

Suppose `ConsolePage` is an explicit anchor and its contract mentions
`Panel`. If two TSX files declare `Panel`, a named import in `ConsolePage`
can identify the matching export. Another contract mentioning `Panel`
needs its own evidence.

The second pass checks imports only in unique first-pass anchors listed
in the document's `related_anchors`. Java imports must match the package
and the importing repository. Named TypeScript imports must identify one
TSX export in the same repository. Relative paths and the convention
`@/` → `src/` are supported. ContractMesh does not evaluate build settings
or follow re-exports. Conflicting or insufficient evidence leaves the tie
open. No inferred link becomes evidence for another automatic selection.

A [symbol binding](manifest-reference.md#symbol_bindings) can select
a specific declaration. The choice stays local to the document.
`contractmesh doctor --symbols --json` lists these decisions in `resolutions`.
Each row keeps the original `origin` (explicit or inferred) and records a
`source` of `import`, `configured`, `declaration` or `module`. The last two
include the declaration location in `evidence`. The `qualified` field names
the actual anchor, which may differ from the documented symbol. None of
these choices implies human review.
The manifest stores these records under `symbol_resolutions` on each source
document. MCP `index_status` reports the number of resolved references in
`symbol_resolution_count` and any `unused_symbol_bindings`.
For an exact symbol hit, `impact_analysis` also returns the documents
linked directly to that anchor. It does not expand their other anchors
or follow another hop through their related contracts.

## Test references and symbol diagnostics

When a documented name has no code match or pending code candidate, ContractMesh
looks for an exact, case-sensitive test symbol. A unique match in the source
repository takes priority. Otherwise, a unique match across repositories is
required. Multiple candidates stay ambiguous. A linked test keeps its
`test_anchor` kind and points back to the document through `related_doc_ids`.
The document lists these links separately under `test_anchors`.

Use an exact contract ID as the query for `related_tests` or `impact_analysis`.
Tests cited by that document appear first with `match="document_reference"`.
Preflight also prioritizes these tests for directly targeted contracts.
A link records a reference. Run the test to verify behavior.

```sh
contractmesh sync --force
contractmesh doctor --symbols
contractmesh doctor --symbols --json
```

Use the forced sync once after upgrading. The doctor command reads the last
manifest without rebuilding. It reports the generation time, unique names
per repository, document occurrences, candidate paths, evidence and test
links. The JSON fields `issues` and `test_links` contain individual records.
MCP `index_status` includes `symbol_categories` and `document_test_links`.

Classification is advisory. Import evidence comes from Java imports, named
TypeScript package imports, PHP namespace imports and Go standard library os calls in eligible files.
For names still unexplained, [Vue package evidence](vue-anchor-coverage.md#external-component-evidence)
requires both a static import in `<script setup>` and a matching component tag in
the same file. This can explain a reference without creating an implementation link.
For inferred references without another explanation, the indexer also checks
[runtime API usage](#runtime-api-usage) in the document's own repository.
An import elsewhere in a workspace is a clue. Multiple packages can expose
the same name. Documentation wording can suggest a configuration directive,
protocol header, UI label or intentional absence. Conflicting classifications
are grouped as `mixed`. Names without sufficient evidence stay `unclassified`.
All these categories remain in the unresolved count. Explicit unresolved
references still produce drift findings when drift detection is enabled.

### Reviewing symbol references

`contractmesh status` and MCP `index_status` separate references that need
review from those with explanations. Use `contractmesh doctor --symbols`
for the full report, or narrow the results.

```sh
contractmesh doctor --symbols --pending
contractmesh doctor --symbols --reason invalid_binding --json
contractmesh doctor --symbols --pending --origin explicit
contractmesh doctor --symbols --explained --source configured
```

The JSON field `symbol_review` summarizes the whole index. Its `pending`
and `explained` counts add up to `occurrences`, one per document and
symbol. `pending_unique` counts repository and symbol pairs with at least
one pending reference. `explained_only_unique` counts the rest. These add
up to `unique`. If two contracts mention `Clock` and only one requires an
explicit link, both references keep their own status. The name counts
once as pending until the explicit link has a destination.

Each issue keeps its original `origin`, `reason`, `category` and
`classification_source`. The additional `review_status` is `pending` or
`explained`. A pending issue can have multiple `review_reasons`. For
example, an invalid binding can leave an explicit name ambiguous.
`symbol_review.by_reason` counts each applicable reason, so its entries
can overlap.

| Review reason | What to check |
| --- | --- |
| `explicit_unresolved` | An explicit reference still needs a target, even with a classification rule. |
| `ambiguous` | Multiple candidate declarations or tests remain. |
| `invalid_binding` | A configured target failed to match uniquely. |
| `capacity` | The index could not add a candidate within the anchor cap. |
| `unclassified` | A reference lacks a usable classification or evidence. |
| `possible_contradiction` | A document describes an absent declaration that appears in eligible code. |
| `mixed_context` | Mentions in one document give conflicting contextual cues. |

Other references with evidence are explained. The `explained_by_source`
counts distinguish inference, configuration and recorded human review.
Ties between example imports do not by themselves create a declaration
ambiguity. Explanations never create links or suppress drift. Unused rules
and bindings remain separate warnings because they may have no current
reference.

Filters combine. `--origin` selects `explicit` or `inferred`. `--source`
selects `inferred`, `configured`, `reviewed`, `structural` or `unknown`.
`--reason` accepts a review reason from the table. The CLI shows all rows
by default. MCP `symbol_diagnostics()` defaults to pending references.
Use `symbol_diagnostics(status="all")` or `status="explained"` to change
the view. The MCP tool accepts `origin`, `source` and `reason` and returns
20 rows by default. Pass `next_offset` as `offset` for the next page.
The maximum `limit` is 100.

`matched` counts filtered references and `returned` counts rows on the
current page. Summary totals stay global. A filtered CLI report limits
`issues`, `contexts` and `local_usages` to matching pairs and leaves
`resolutions` and `test_links` empty. The full CLI JSON preserves the
original lists and ordering. Both interfaces read the last completed
index. If review data is unavailable, run `contractmesh sync --force`.

### Choosing evidence for a document

`contractmesh doctor --symbols` shows where a source example came from.
For example, a Java service and an icon library might both import `Clock`.
A contract that lists the service in `related_anchors` can prefer the Java
import while another contract prefers the icon. The selection is advisory.
It leaves anchor resolution, drift checks and the unresolved count intact.

The indexer ranks eligible locations separately for each document and name.

| Scope | Evidence |
| --- | --- |
| `explicit_anchor` | A unique explicit anchor in the document or a validated binding points to the file. Automatically inferred links do not vote. |
| `module` | Nearby inline code names a repository, directory or file. Vue evidence can also use a unique source path in the document or an explicitly named repository on the mention line. |
| `operation` | A term from nearby inline code matches the source filename, such as `queue_ready` and `QueueWorker.java`. Go `os` calls use the adjacent command or path and a whole filename stem. |
| `repository` | The file belongs to the document's repository or that of a direct anchor in a multi-repository scan. |
| `global` | The workspace supplies an example without a more specific match. |

The scan looks up to 240 characters before and 160 after the mention on
the same line. Nearby prose can refine a module or operation match.
A qualified PHP service lookup in a Go raw string can supply an
`embedded_php` hint when a real PHP import corroborates the type, the
document mentions PHP and the file matches an anchor, module or operation.
The indexer neither runs embedded code nor copies it into the diagnostic.

In `--json` each source-backed issue has an `evidence_selection`. The
`status` is `selected` or `tied`. Inspect `top` for the best matches and
`alternatives` for lower-ranked ones. Each list shows up to eight locations,
reserving space for distinct providers before filling the remaining slots
in rank order. Entries include paths, one-based lines, source kinds, scopes
and applicable packages or matched terms. `candidate_count` and `top_count` cover the full sets, counting
one example per file and package. Equal matches stay tied regardless of
directory order. The issue's `packages` lists the leading providers. When a
rule supplies the classification, the automatic result stays under `inference`.

The JSON report and MCP `index_status` summarize `external_evidence_scopes`
per document and symbol. This counts automatically classified external
references only. Fields, translations and literal examples use the same
selection logic without contributing to that count.

### Runtime API usage

A contract might say that `Options.retries` is an `Integer`. A declaration
of `private Integer retries;` in `Options.java` can explain the type.
An unrelated `Integer` field in the same repository leaves the reference
pending. These examples use the same index policy and review rules as other
inferred evidence. They never satisfy explicit anchors or record a human
review.

| Provider | Evidence required |
| --- | --- |
| `java.lang` | A matching field for `Integer` or `Boolean`, a numeric query example such as `page=2147483648` with a matching `Integer` parameter, or a throw or catch for `NumberFormatException` or `IllegalArgumentException`. |
| Servlet | A `getRemoteAddr()` or `getServerName()` call on a parameter or local variable typed as the imported `HttpServletRequest` in the same method. |
| Vue | A live `<Teleport>` template tag without a conflicting script binding. |
| Web API | A constructor or `window` property read for `AbortController`, `BroadcastChannel` or `AudioContext` in eligible JS, TS, TSX or Vue setup code. Plain JS files contribute only this evidence. |
| Go | An unaliased standard library import and the corresponding `http.ProxyFromEnvironment` selector, `tls.Config` field `InsecureSkipVerify`, or `HideWindow` assignment after initializing the same receiver's `syscall.SysProcAttr`. |
| Windows DLL | A package-level `windows.NewLazySystemDLL` and `NewProc` binding plus a `Call` on that procedure in the same Go file. Conflicting DLL providers leave the reference pending. |

In `doctor --symbols --json` and MCP `symbol_diagnostics`, inspect
`evidence_selection.top` for the provider (`package`), `usage`, file and
one-based line. For a Windows procedure the line points to the call and
`binding_line` points to `NewProc`. The procedure remains external.

For these examples the indexer can prefer a source filename, Java class or
corresponding test named in inline code in the document. After direct
anchors, exact Java cues take priority over filename similarity. These
include a documented error code thrown by the catch handler on the matching
path, a named method containing a getter, or methods in that file cited on
the same document line. Equal candidates stay tied. These checks use
source patterns with limited scope and shadow detection. Dynamic bindings,
indirect calls and arbitrary library types can still require review.

### Shorthand and named consumers

These additional checks apply only to inferred names still lacking a
declaration or explanation. They preserve the original reference and
its location. They do not create aliases, implementation links or human
reviews.

- A contract listing `Entry` under “Models” can refer to `EntryModel`
  when it also names `EntryControllerImpl`. The controller must declare
  the model as its generic argument and the import or package must agree
  with a unique declaration in that repository. The category is `model`.
- A list such as “`itemHealthScore`, `CurrentState` and `At`” can
  abbreviate `itemHealthCurrentState`. The other two fields must share the
  prefix on the same Java class. The `field` evidence keeps tied owners.
- For a cleanup of `SecurityContext` and other contexts, a Spring
  `SecurityContextHolder.clearContext()` call must be accompanied by
  the other documented clear calls in the same block.
- For a byte limit described with `LimitReader`, a nearby consumer list
  such as “- worker: `Download`” identifies the repository and entry
  function. The scan follows up to three direct calls in the same Go
  package and directory. It requires a unique use of `io.LimitReader`
  with a matching shifted size constant, allowing one extra byte to
  detect overflow. The evidence shows the call chain. This static check
  cannot prove that the caller enforces the limit at runtime.

### Local usage suggestions

A contract can describe `queue-clear` and mention `RemoveAll`. Suppose
`ClearQueue` in `internal/queue.go` calls `os.RemoveAll(dir)`. The package
`os` provides the function. The local code anchor is `ClearQueue`.
`contractmesh doctor --symbols` lists this as a suggestion for review.
`RemoveAll` stays in the diagnostic totals.

The manifest and `doctor --symbols --json` expose `local_usages` separately.
MCP `impact_analysis` returns matching suggestions for an exact function
name, external name (including `os.RemoveAll`) or contract ID. The `repo`
filter applies to the repository containing the use. `preflight_change`
includes `details.local_usages` for the requested symbols, paths or contract
IDs. `index_status` reports `local_usage_count`. All suggestions have
`trust_level` set to `inferred`. They never expand the returned contracts,
add reverse links, resolve names, suppress drift or change risk scores.

Each suggestion identifies the document and its line, the qualified name,
the source file and use line, the enclosing `function`, the indexed
`local_symbol` and a reason. Lines start at one. There are two Go cases.

- `call` requires a real `os` import and an adjacent inline command or path
  component with at least two matching terms. These must identify the
  filename stem and the exported function that contains the call. A generic
  `RemoveAll` mention alone is insufficient.
- `field_argument` records a typed field read and the function that receives
  it. For example, a private reader could pass `st.Blocks` and `st.Bavail`
  to `MeasureCapacity`. A document mentioning capacity, `Blocks` and `Bavail`
  can support a suggestion for `MeasureCapacity`. The reader is recorded as
  `function` and the consumer as `local_symbol`. The field must appear as
  a direct argument in the position of a like-named parameter.

The analysis uses masked, policy-eligible source and requires one selected
location, a matching indexed function in the same file and distinct
document evidence. It skips tied candidates, configured decisions and
context-only mentions. It recognizes simple top-level Go functions, plain
single-component imports and explicit `var` declarations for typed fields.
Aliases, closures, indirect flows and cross-file calls are outside this
analysis. These static patterns cannot establish runtime behavior.

### Semantic evidence and provenance

The diagnostic pass can identify Go struct fields and typed variable
accesses, string values near documented defaults or options, translation
calls and comparisons to a UI design. It uses patterns within eligible
source files and the document itself. These clues can be incomplete, for
example when Go variables shadow one another or two packages use the
same message. They never add code anchors.

### Display values and translation catalogs

For an inferred name that still has no link, ContractMesh checks whether
the surrounding text and a matching source location agree. Examples
include a list of accepted values and a Java string comparison, a command
output prefix tested by Go's `strings.HasPrefix`, a Windows registry value
passed to `SetStringValue`, or a wildcard slot such as `*RowFilter` whose
suffix is appended in a Vue template. Each mention must support the same
interpretation. An ordinary use elsewhere in the document keeps this
inference from applying.

A menu action can be identified across repositories. Suppose the contract
says “**UI (viewer):** menu actions (`Publish` / `Archive`)”. The viewer
has an eligible `locale/en.json` containing the following entries.

```json
{"page": {"itemMenu": {"publish": "Publish", "archive": "Archive"}}}
```

If the viewer's TypeScript or Vue setup script maps `publish` to
`page.itemMenu.publish`, the diagnostic can explain `Publish` as a
translation. A value in another application's catalog cannot supply
the missing consumer. Without an explicit UI owner in the sentence,
the search stays in the document's repository.

The scan reads nested JSON objects in eligible `locale`, `locales`, `lang`,
`i18n`, `l10n` and `translations` directories. A malformed catalog is
skipped. Duplicate keys exclude the affected branch. Catalogs provide
evidence only and do not become searchable documents. Other supported
patterns include numbered names, preset labels, boolean and audit text,
and PDF labels with a named dictionary section and Java consumer.

Inspect `evidence_selection.top` in `contractmesh doctor --symbols --json`
or MCP `symbol_diagnostics` with `status="explained"`. Translation evidence
includes the consumer's `path` and `line`, the `catalog_key` and up to
eight `catalog_paths`. Identical translations of a key across locales
count once per consumer. If several PDF keys support the same caption,
the category is `label` and the candidates remain visible. An explanation
records an inference and never satisfies an explicit anchor obligation.

### Classification sources

`origin` describes where the name appeared in documentation. The separate
`classification_source` describes how its category was chosen. It can be
`inferred`, `configured`, `reviewed`, `structural` (ambiguity or capacity)
or `unknown`. [Document-scoped rules](manifest-reference.md#symbol_rules)
retain the original inference and evidence. Rules apply only to missing
names. The CLI's `classification_sources` and MCP's
`symbol_classification_sources` count document references. Category counts
use unique repository and symbol pairs. Different categories across
documents give a single `mixed` entry.

## PHP types and Go methods

Allow only the source roots needed by the project. For example, a single
repository can include these patterns alongside its documentation:

```yaml
index:
  mode: allowlist
  include:
    - docs/**
    - modules/*/lib/**/*.php
    - internal/**/*.go
```

PHP references use the short names of classes, interfaces, traits and enums.
A simple namespace import such as `use Vendor\Clock as Timer;` can supply
evidence for an external name. Class names shared by multiple namespaces
in the same scope stay ambiguous without a binding. The collector skips vendor trees, tests,
and symlinks. It uses declaration patterns without executing PHP.

For Go, prefer qualified names in a document:

```yaml
related_anchors:
  - Handler.Apply
  - FileStore.Update
```

The indexer recognizes exported methods on pointer and value receivers,
including generic receiver types, and signatures in named interfaces.
A bare method name can link through an alias when the receiver is unique
in scope. If several receivers match without a binding, `contractmesh doctor --symbols`
lists the candidates. Qualified methods remain searchable within the
remaining anchor budget, without a reverse link from the ambiguous mention.
The indexer does not infer which concrete type implements an interface.
Use the qualified name in MCP symbol queries for precise retrieval.

These extractors use source patterns. Grouped PHP imports, dynamic names,
embedded Go interfaces and complex nested signatures can require manual review.
Rebuild with `contractmesh sync --force` after upgrading.
