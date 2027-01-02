# Workspace automation

Start in a [configured workspace](../README.md#use-in-your-project). Review
`contractmesh.yml` and `.contractmeshignore` before enabling automatic indexing.
The following commands are independent. Regular `contractmesh init --here`
leaves hooks and agent instructions alone.

## Refresh local knowledge

```sh
contractmesh sync
contractmesh sync --quiet
contractmesh sync --force
```

Sync checks the workspace on demand. It also works outside Git. It compares
paths, size, timestamps and inode metadata for files within the index policy,
including new files and deletions. A change to the manifest or ignore file
also triggers a full rebuild. The first sync establishes a baseline, even
if you previously ran `contractmesh index`. A manual index build invalidates
that baseline.

An unchanged index is reused until the next sync after 24 hours, or until
index files or referenced chunks go missing. Sync also rebuilds an older
index when two entries share a filename after case or Unicode normalization.
Use `--force` after upgrading
the tool or restoring files with preserved metadata. Use `--quiet` to
suppress successful output. Failures return a nonzero exit code.

Sync stores its fingerprint and build lock in `.contractmesh/cache/`. Concurrent
builders share a workspace lock. A change detected during the build leaves
the baseline invalid. Retry once the working tree settles. There is no
background process or scheduled job.

## Optional agent integrations

[Compare client events and local feedback](agent-integrations.md) for
Codex, Claude Code and Cursor. Git hooks for index refresh are separate.

## Codex hooks before editing

In a trusted workspace, use the checkout's installed CLI to preview the
[Codex command hooks](https://developers.openai.com/codex/hooks/). Check
the index policy and which [decision rules](intent.md) apply first.

```sh
contractmesh sync
contractmesh agent-hooks codex --print-config
```

The command prints JSON for a POSIX shell and leaves your settings alone.
Merge the three event entries into the project's local `.codex/hooks.json`,
preserving other hooks. If upgrading, replace the old ContractMesh entries
and include `PostToolUse`. Keep the absolute launcher and workspace paths
local. Review the commands in Codex with `/hooks` before trusting them.
Regenerate the entries if you move the checkout or change installations.
Remove just these entries to disable the integration.

Try asking Codex to improve the README in this checkout. Before the first
model request, `UserPromptSubmit` runs the same local preflight as
`contractmesh intent --task "Improve the README"`. The agent receives the
positioning rule, the product contract and the accepted ADR. It should
compare its plan with the rule before editing. Search suggestions carry
their own trust labels. A missing match leaves coverage uncertain.

`PreToolUse` checks the current turn and decision versions. For
`apply_patch` and recognized shell writes it checks paths against the
workspace policy and looks for additional decisions. By default this is
advisory. The tool can run before the model reads the new context.
To pause before writing, generate all entries with

```sh
contractmesh agent-hooks codex --guard --print-config
```

With this option, a generic request such as “Adjust formatting” followed
by an edit to `README.md` can trigger a pause with the newly relevant
positioning rule. Read it and review the plan. When there is no recorded
plan review, retrying the same scope can proceed after that first pause.

### Reuse an MCP plan review

Pass the original task and the exact workspace-relative paths to
`review_intent`. The `PostToolUse` hook matches the MCP result to its
pending call and recomputes the packet locally. An `agent_aligned` plan
avoids repeating a pause for the same rules, files, session, turn, task
and decision versions. A new plan invalidates the previous result.
Pending, uncertain or conflicting reviews for that scope need another
review before a guarded edit. A stale decision or missing index requires
a fresh prompt after checking the workspace and running `contractmesh sync`.
The MCP server stays read-only. The hooks never grant permissions or
record a human decision. Keep using [plan and completion review](intent.md)
to compare the actual change with the plan.

### Terminal coverage

The hook recognizes common commands with literal destinations, including
`>`, `>>`, here-documents, `sed -i`, `perl -pi -e`, `tee` and simple Python snippets
using `Path.write_text`, `Path.write_bytes` or `open` in write mode. It
analyzes syntax locally without running the command. A recognized write
to an excluded path or through a symlink is denied in guard mode. Prefer
`apply_patch` if a command's destination is ambiguous.

The parser covers a subset of shell and Python syntax. It can miss or
misidentify targets in complex pipelines, generated paths, shell functions
and scripts launched by name. Unrecognized commands and other MCP tools
receive a freshness check only. Writes by other editors, disabled hooks,
timeouts and client failures can bypass these checks.

### Data and limits

The hook reads the event on stdin and runs locally without a separate
model or a running MCP server. **Codex can send returned context to its
configured model provider**, including excerpts from private documents.
Treat indexed text as evidence. Review the project's data policy before
enabling the hooks.

The hook uses the existing index, checks the configured intent contracts,
bindings and linked accepted ADRs against the current files, and limits
context to 4,000 characters. Use full preflight for omitted evidence.
Tasks support up to 20,000 characters and edits up to 100 paths.
The latest turn per workspace, client and session uses local fingerprints
in `.contractmesh/cache/agent-hooks/`. This cache stores no raw prompts,
patches, commands, plans, assessments or document excerpts. Clearing it
invalidates outstanding turns.
These command hooks are independent of the Git hooks below.

## Git hooks

Use an installed CLI (pipx or a virtual environment) at the Git root of a
trusted workspace. The hooks run synchronously and index the working tree,
including edits outside the last commit. Review configuration changes in
branches you check out.

```sh
contractmesh hooks install
contractmesh hooks status
contractmesh hooks uninstall
```

Installation checks for conflicts, runs an initial sync and creates local
`post-commit`, `post-merge`, `post-checkout` and `post-rewrite` hooks. Git
shares the hooks directory between linked worktrees. Each hook uses the
current checkout and skips branches without `contractmesh.yml`. A failed
sync warns on stderr and leaves the Git operation successful.

Hooks use the Python environment that installed them. Uninstall before
moving or deleting that environment. Installation and removal stop if a
hook differs from the generated script or if Git uses `core.hooksPath`.
With a hook manager or an existing script, keep it and add this step at
the appropriate point in its workflow:

```sh
contractmesh sync --quiet || echo 'ContractMesh sync failed' >&2
```

## Agent instructions

```sh
contractmesh agents init
```

Review the diff and share `AGENTS.md` with your team if appropriate. The
command creates the file or appends a block delimited by
`<!-- contractmesh:begin -->` and `<!-- contractmesh:end -->`. Rerunning
updates only that block. Keep custom rules outside the markers. Remove
the block to opt out. Duplicate or incomplete markers stop the update.

Agents that read this file get instructions for [finding decisions from
a task and reviewing a plan](intent.md), selecting tests, reviewing
documentation and checking the actual edits. [Configure the MCP client](mcp-clients.md)
separately for the same workspace. These instructions guide the agent.
They do not install a client, execute tests or enforce a merge policy.
