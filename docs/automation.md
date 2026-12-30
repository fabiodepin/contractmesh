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
