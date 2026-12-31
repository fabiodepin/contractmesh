# MCP client setup

ContractMesh runs a local server over stdio. It lets a coding agent inspect
contracts, source locations, test suggestions, and change impact. Run one
instance per workspace.

## Choose a tool by task

Display titles describe actions. Client configurations and calls still use
the original tool names.

| Question | Tool | Input |
|---|---|---|
| Who owns this rule and where is it implemented? | `impact_analysis` | Behavior, gap ID or symbol |
| What has the team already decided? | `preflight_change` | Task, optional category and any known symbols, files or contract IDs |
| Does the plan respect those decisions? | `review_intent` | Same scope and a plan or cited plan review |
| What is committed and what is still local? | `branch_context` | Current branch and optional base |
| Which rules and tests does this PR touch? | `pr_impact` | Base and head Git refs |
| Which documents need review for this change? | `documentation_impact` | Worktree or committed diff |
| Did these files meet their obligations? | `completion_check` | Explicit changed paths |
| What mismatches already exist across the workspace? | `list_drift` | Last index built with drift detection |

The default tool list retains the legacy `docs_drift_check` adapter. Set
`CONTRACTMESH_HIDE_DEPRECATED=1` in the server environment to omit it from
`tools/list`, as in the Glama demo. Direct calls still return the legacy
response. Clients that require discovery of the old name should leave this
variable unset or migrate to `documentation_impact`. Restart the server
after changing the setting.

## Prepare the workspace

Install Python 3.10+ and [pipx](https://pipx.pypa.io/). From your project
root, install the MCP extra and initialize the project once.

```bash
pipx install "contractmesh[mcp]"
contractmesh self check
contractmesh init --here
contractmesh index --show-policy
```

Review the paths in `contractmesh.yml` and `.contractmeshignore` before the
first `contractmesh sync`. For a disposable workspace with a contract and
tests, follow the [demo](../README.md#try-the-demo).

## Generate settings

The PyPI package includes `contractmesh mcp config` from version 0.4.0.
For an older installation, [upgrade ContractMesh](../README.md#upgrade-to-061)
or use the [manual configuration](#manual-configuration).

Run the command for your client inside the initialized workspace. It prints
a configuration to standard output and leaves existing files unchanged.
The generator works before the first index build. Run `contractmesh sync`
before querying the server.

| Client | Command | Where to merge the entry |
|---|---|---|
| [Cursor](https://cursor.com/docs/context/mcp) | `contractmesh mcp config --client cursor` | `.cursor/mcp.json` in the project or `~/.cursor/mcp.json` globally |
| [Claude Code](https://code.claude.com/docs/en/mcp) | `contractmesh mcp config --client claude-code` | `.mcp.json` at the project root |
| [Claude Desktop](https://modelcontextprotocol.io/docs/develop/connect-local-servers) | `contractmesh mcp config --client claude-desktop` | `claude_desktop_config.json` under Settings → Developer → Edit Config |
| [Codex](https://developers.openai.com/codex/mcp) | `contractmesh mcp config --client codex` | `~/.codex/config.toml` or the trusted project's `.codex/config.toml` |

To target another workspace, put `--workspace` before `mcp`.

```bash
contractmesh --workspace "/path/to/my project" mcp config --client codex
```

The output contains absolute paths to the current CLI installation and
the selected project. Keep them local. Regenerate the entry if you move
the project or switch Python environments. Global entries always point to
the specified project, even when another project is open.

In JSON, merge the `contractmesh` entry into `mcpServers`. In TOML, add or
update the `[mcp_servers.contractmesh]` table once. Preserve unrelated
entries. To use multiple workspaces in one client, give each server a
distinct name.

## Manual configuration

The server command is `contractmesh --workspace /absolute/path/to/project mcp`.
Use `command -v contractmesh` and `pwd` in the project on macOS or Linux.
In PowerShell, use `(Get-Command contractmesh).Source` and `(Get-Location).Path`.
Replace both paths below. Double each Windows backslash in JSON and TOML
double-quoted strings.

### Cursor and Claude Desktop

```json
{
  "mcpServers": {
    "contractmesh": {
      "command": "/absolute/path/to/contractmesh",
      "args": ["--workspace", "/absolute/path/to/project", "mcp"]
    }
  }
}
```

### Claude Code

Use the JSON above with `"type": "stdio"` inside the `contractmesh` object.
See the [full example](../README.md#mcp-setup).

### Codex

```toml
[mcp_servers.contractmesh]
command = "/absolute/path/to/contractmesh"
args = ["--workspace", "/absolute/path/to/project", "mcp"]
```

### Gemini CLI, Cline, Roo and other stdio clients

For clients with an `mcpServers` object, start with the
[JSON example](#cursor-and-claude-desktop). Otherwise use the same
`command` and `args` in the client's server settings.

## Verify the connection

Restart the client, review the server entry and enable it. Ask the agent
to call `index_status` and compare the document count with
`contractmesh status` in the project. In the demo, a call to
`preflight_change` for `ExampleService.greet` should suggest `TestExampleService`.

- If the client cannot launch the command, run `contractmesh self check`
  in the installation you used to generate the entry. Check that the
  executable exists and the MCP dependency is installed.
- If the server opens the wrong project, verify the absolute path after
  `--workspace` and restart the client.
- If the index is missing, run `contractmesh sync` in that workspace.
  The plain `contractmesh mcp` command waits for a client on stdio.

## Tool Surface

| Tool | Use |
| --- | --- |
| `index_status` | Check index health before retrieval. |
| `symbol_diagnostics` | [Review pending or explained symbol references](retrieval-model.md#reviewing-symbol-references) by reason, origin or classification source. |
| `fetch_hits` | Retrieve grounded docs, chunks and related anchors. |
| `impact_analysis` | Build a Change Impact Graph with contracts, ADRs, owners, anchors, tests and gaps before changing behavior. |
| `explain_index_path` | Check whether the index policy includes a workspace-relative path. |
| `preflight_change` | Start with `task` and optional `category`. Add `symbol`, `symbols`, `paths` or `contract_ids` when known. |
| `review_intent` | [Review a plan, draft or changed files](intent.md). Use `plan_review` to submit a plan and assessments together. |
| `validate_change_spec` | [Review a proposal](spec-driven.md#review-a-feature) with preflight evidence and potential conflicts with documented limits (`path`). |
| `suggest_spec_promotions` | [Review post-merge suggestions](spec-driven.md#after-a-merge) from local Git history (`path`, optional `merge` and `base`). |
| `completion_check` | Verify changed paths against contract obligations (`paths_changed[]`). For intent reviews, repeat the task and scope, pass the baseline and submit fresh feedback. |
| `related_tests` | Find tests related to a behavior query or symbol. |
| `orient_workspace` | Summarize services, routes, layers, and top contracts; structural evidence is inferred. |
| `bootstrap_review` | [Start with ranked evidence](bootstrap-with-ai.md#review-order) using `repo`, `focus` and `limit` (1–20). Opt into [local Git history](bootstrap-with-ai.md#local-git-history) with `history_limit=200`. |
| `bootstrap_draft` | [Prepare or preview a contract](bootstrap-with-ai.md#draft-one-contract) using `group_id` and optional `repo`, `history_limit` and `proposal`. Both calls are read-only. |
| `bootstrap_verify` | [Review a draft independently](bootstrap-with-ai.md#independent-review) with the same group and proposal. Pass `review` to compare findings. |
| `list_drift` | List optional drift findings when `index.drift` is enabled. |
| `evolution_trace` | Trace optional evolution links when `index.git_mining` is enabled. |
| `pr_impact` | Map git diff/PR to contracts, ADRs, anchors, tests, gaps and documentation impact. |
| `review_pull_request` | [Review committed changes](pr-reviews.md), classify evidence applicability and validate cited findings locally. |
| `learn_from_pr_reviews` | Suggest recurring rules from local review data. No API access or policy changes. |
| `branch_context` | Branch + local changes + related contracts. |
| `suggest_tests_for_diff` | Tests and commands for changed files. |
| `documentation_impact` | Evidence-based docs review (`none` / `possible` / `confirmed`). |
| `docs_drift_check` | Deprecated alias of `documentation_impact`. |
| `list_gaps` | Browse known gaps by id, prefix or repo. |
| `search_docs` | Explore document metadata and snippets. |
| `get_chunk` / `get_doc_chunks` | Deepen retrieval when results are truncated. |

## Security Notes

- The MCP server runs locally over stdio.
- It exposes indexed context and retrieval evidence, not write operations.
- Do not index secrets, tokens, customer data or private endpoints.
- Use `.contractmeshignore` to exclude sensitive files and generated artifacts.
- Review docs and generated context before sharing agent logs externally.
- Generated local indexes live under `.contractmesh/index/` and are ignored by Git.

See [Security and privacy](security-privacy.md) for the full model and current
limitations.
