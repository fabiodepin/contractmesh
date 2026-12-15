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
mentions a missing symbol, a second pass looks for named Java and TSX
declarations in eligible files. This includes Java annotation types,
React components and local route guards. The pass respects the workspace
index policy, skips tests and symlinks, and uses remaining capacity per
repository. It checks explicit references before inferred names. Existing
anchors keep their slots.

The second pass prefers a declaration in the document's repository and
otherwise looks across repositories. Multiple candidates in the selected
scope remain ambiguous. The extractor uses declaration patterns, so a name
match is evidence to review. It does not establish runtime behavior.

Run `contractmesh sync --force` after upgrading, then `contractmesh status`.
The MCP tool `index_status` exposes `unresolved_symbols` with three lists:

- `explicit` contains unresolved names from `related_anchors`.
- `inferred_only` contains remaining unresolved names extracted from text.
- `ambiguous` is a subset of the first two groups, counted once in the total.

Only explicit unresolved names generate anchor drift findings. The existing
unique counter still counts repository and symbol pairs across both groups.
The total counter counts each name once per source document. Inspect
`symbol_diagnostics` on a document in the manifest for its origin, reason
and candidate paths when available. Use `contractmesh index --explain PATH`
to see which symbols the last build discovered through document references.
