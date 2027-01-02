# Decisions before implementation

Try `contractmesh demo` first. On a trusted project, check the index policy,
run `contractmesh sync` and `contractmesh check`, and try
`contractmesh intent --task "your request"`. Configure [intent rules](intent.md)
for the decisions that should require review. Search suggestions alone
do not trigger the guard.

When you know the planned files, pass them to `preflight_change` or run
`contractmesh intent --path src/pages/UserPage.tsx`. Path-aware hooks can
also surface [applicable obligations](obligations-model.md) as advisory
context. A rule with severity `block` is evaluated at completion and PR
review. Its presence alone never pauses an edit.

## Preview project hooks

Use a persistent CLI installation on a POSIX system. Run just the command
for your client. Each prints JSON without changing any client settings.

| Command | Local destination | When context arrives |
|---|---|---|
| `contractmesh agent-hooks codex --print-config` | `.codex/hooks.json` | At prompt submission, with path checks on patches and recognized terminal writes. |
| `contractmesh agent-hooks claude-code --print-config` | `.claude/settings.local.json` | At prompt submission, with checks on Write, Edit, MultiEdit, NotebookEdit and recognized Bash writes. |
| `contractmesh agent-hooks cursor --print-config` | `.cursor/hooks.json` | A session reminder, then selected rules after a tool result. The optional guard can deliver required rules by pausing a first write. |

Inspect the absolute launcher and workspace paths. Merge the generated
entries with your existing hooks and keep machine-specific settings local.
Only enable trusted commands. Check client permissions, reload the project
and verify the configured events. Remove just the ContractMesh entries
to disable them. Regenerate the entries after moving the project or CLI.

Add `--guard` to the preview command to ask the client to pause a recognized
write that needs context. The default is advisory. A hook can be disabled,
time out or miss an unsupported tool or command. [Terminal coverage and
Codex review reuse](automation.md#terminal-coverage) describe the limits.
A hook never approves a plan. The model provider may receive returned
context, including private excerpts. Check the project's data policy.

- [Claude Code](https://code.claude.com/docs/en/hooks) associates events
  with a session. If no turn ID is supplied, each submitted prompt replaces
  the previous context for that session. Avoid concurrent prompts in one session.
- [Cursor](https://cursor.com/docs/hooks) uses version 1 project hooks for
  a single workspace root. Its submission event cannot inject task context.
  The adapter uses `postToolUse` for advisory delivery. A direct edit can
  already have run when the context arrives. Guard mode checks recognized
  file and Shell tools before execution. Tab completions and multi-root
  configurations are outside coverage.
- Reusing a reviewed plan needs paired tool IDs, arguments and a complete
  MCP response matching local evidence. A client may redact that response.
  Keep using the [review workflow](intent.md) when no receipt is available.

## Optional local feedback

Append `--record` when generating the client configuration. Use both
`--guard --record` to record pauses and receive their random IDs.
Recording is off by default. The CLI reads local records only.

```sh
contractmesh agent-hooks stats --days 7
contractmesh agent-hooks feedback PAUSE_ID useful
contractmesh agent-hooks stats --days 7 --json
```

Replace `PAUSE_ID` with the identifier shown in a denial or the report.
Choose `useful`, `unnecessary` or `neutral`. A later label replaces the
previous one. Leave the rating to the user. Unrated pauses remain separate.
Feedback has no effect on permissions or future reviews.

Tasks count successful submission events. Matched tasks had at least one
required rule in the initial packet. Unavailable counts unsuccessful
preflights. Interruptions count denial responses, including retries.
These figures cannot establish whether the agent understood a rule.

Each activity file contains the UTC date, client, event kind and optional
label. The filename uses a random ID. No prompts, excerpts, command text,
paths or session identifiers are recorded here. Records remain under
`.contractmesh/cache/agent-hooks/activity/` until you clear that directory.
The reporting window filters records without deleting them. Keep this cache
out of version control. Remove `--record` from all events to stop collection.

## Spec Kit

In an initialized Spec Kit 1.5+ workspace, export this project's integration
to a new directory. Inspect the manifest and command before installation.

```sh
contractmesh integrations spec-kit ./contractmesh-extension
specify extension add --dev ./contractmesh-extension
```

The extension registers `speckit.contractmesh.decisions` at `before_plan`.
Check the registration in `.specify/extensions.yml`. The command briefs
the agent on contracts and tests before it writes the feature plan.
[Proposal indexing](spec-driven.md) is optional. The extension is distributed
with ContractMesh and can be used locally without a catalog entry.
Remove it with `specify extension remove contractmesh` if no longer needed.

## Superpowers

Export the companion skill for inspection in a new directory.

```sh
contractmesh integrations superpowers ./contractmesh-decisions
```

Review `SKILL.md` and place the folder in your client's supported project
skills directory, such as `.claude/skills/contractmesh-decisions/` for
Claude Code. Ask the agent to use `contractmesh-decisions` during
[Superpowers](https://github.com/obra/superpowers) brainstorming. It
contributes existing decisions and tests to the same plan. Client skill
discovery varies. This standalone skill leaves Superpowers unchanged.
Remove the copied folder to disable it.
