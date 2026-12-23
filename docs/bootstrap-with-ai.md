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
4. Preview local evidence, then save the drafts you want to review.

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

## Review a suggestion

Start with a specific repository using `contractmesh bootstrap --suggest --repo api`
when `api` is a name in `contractmesh.yml`. The CLI shows one example per kind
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
I want to adopt ContractMesh in this workspace.
If ContractMesh is not initialized, run: contractmesh init --here

Analyze the repository structure and propose:
- contractmesh.yml
- docs/contracts/
- docs/adrs/
- docs/known-gaps.md

Show a plan before writing files.
Mark uncertain findings as TODO.
```

## Layout

Generated indexes live under `.contractmesh/index/`.
Draft bootstrap output lives under `.contractmesh/generated/`.

Do not move your repositories into the ContractMesh tool repository.
Point `contractmesh.yml` at paths inside your project.
