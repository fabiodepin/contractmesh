# ContractMesh

[![Tests](https://github.com/fabiodepin/contractmesh/actions/workflows/checks.yml/badge.svg)](https://github.com/fabiodepin/contractmesh/actions/workflows/checks.yml)
[![PyPI](https://img.shields.io/pypi/v/contractmesh)](https://pypi.org/project/contractmesh/)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
![Local-first](https://img.shields.io/badge/local--first-yes-green.svg)
![MCP compatible](https://img.shields.io/badge/MCP-compatible-purple.svg)

**Give your coding agent the rules it needs to check before changing code.**

ContractMesh connects a proposed change to your team's behavioral contracts,
architecture decisions, known gaps, and tests. It runs locally and exposes
that context to coding agents through the Model Context Protocol (MCP).

[Try the demo](#try-the-demo) · [Use in your project](#use-in-your-project) · [Connect your agent](docs/mcp-clients.md) · [Trust model](#trust-model)

![ContractMesh flags an open gap and finds the test that fails when a blank name returns a greeting instead of raising ValueError.](docs/assets/preflight.gif)

## What would this change break?

A developer asks an agent to return `"Hello, guest"` for a blank name.
The [draft contract](contractmesh/templates/basic/docs/contracts/example-contract.md)
describes the greeting but leaves blank input unspecified. Where should the agent look next?

1. **Check the risk.** `preflight_change` flags an open gap linked to the contract.
   The gap in this sample is a placeholder. It explains the high risk rating,
   but says nothing about blank names.
2. **Find the evidence.** `related_tests` points to
   [TestExampleService](contractmesh/templates/basic/tests/test_example.py).
   One test explicitly expects `greet("")` to raise `ValueError`.
3. **Make the decision explicit.** Returning a greeting would change existing
   behavior. The agent can now ask whether callers should still get an error
   before it rewrites the test.

The animation condenses actual MCP responses and a separate Python test run
in the bundled example. ContractMesh finds the test. Your test runner verifies the change.

## Try the demo

Use Python 3.10+ and [pipx](https://pipx.pypa.io/) in a fresh directory.

```bash
pipx install "contractmesh[mcp]"
mkdir example-test
cd example-test
contractmesh init --here --template basic --with-examples
contractmesh index
contractmesh check
```

[Configure your MCP client](docs/mcp-clients.md) to launch `contractmesh mcp`
with the absolute path to `example-test` as its working directory. Then ask your agent:

> Before editing anything, call `preflight_change` and `related_tests` with
> `symbol="ExampleService.greet"`. Read the linked contract, gap, and test.
> What would break if a blank name returned "Hello, guest"? Cite the files.

The preflight card includes the following lines.

```text
Risk: HIGH
Why: touches known enforcement gaps
Review: APP-CONTRACT-001, APP-KG-001
Run: TestExampleService
```

<details>
<summary>Reproduce the test failure without an MCP client</summary>

Run the baseline in `example-test` (macOS or Linux):

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Both tests pass. In `src/example.py`, change the blank-name branch:

```diff
-            raise ValueError("name is required")
+            return "Hello, guest"
```

Run the same command again. `test_greet_returns_message` still passes.
`test_greet_rejects_empty_name` fails with `AssertionError: ValueError not raised`.

</details>

## How teams use ContractMesh

**Before editing a service.** In a multi-tenant email platform, a preflight
on mailbox creation surfaced license capacity checks and tenant isolation
risks. It also suggested an integration test for license limits. That gives
the agent a concrete case to verify: what happens when a tenant at its limit
tries to create one more mailbox?

**During review.** Ask an agent to inspect a branch against the decisions
your team already recorded:

> Run `pr_impact` with `base="main"` and `head="HEAD"`. For each affected
> contract, show the changed file and the relevant test. Use
> `documentation_impact` with the same base and head and `include_worktree=false`
> to identify any decisions we should revisit.
> Label inferred relationships separately.

**Before marking work complete.** Pass the changed paths to `completion_check`.
Check how many obligations applied. In the greeting demo, the result for
`src/example.py` is `passed` with **zero applicable obligations**.
The test above still matters.

## Why ContractMesh?

**Facts first. Inference second.** A reviewed decision, a draft suggestion,
and a relationship inferred from source code carry different weight.
ContractMesh keeps their provenance visible so an agent can explain why
it believes a rule applies. Teams choose which paths to index through an
explicit allowlist. [Bootstrap](docs/bootstrap-with-ai.md) can suggest
initial drafts for human review.

### How it complements other tools

| Category | What it optimizes | Role of ContractMesh |
|---|---|---|
| Code search and RAG | Finding relevant implementation | Adds explicit decisions, limits, and risks |
| Agent memory | Persisting and recalling context | Adds trust, provenance, and human promotion |
| Spec-driven development (Spec Kit, Kiro, OpenSpec) | Driving a change through spec → plan → tasks | Independent trust/provenance layer across heterogeneous knowledge |
| Portals and documentation | Organizing knowledge for people | Makes that knowledge retrievable by agents at runtime |
| API contracts and tests | Validating executable interfaces | Records intent, compatibility, and limits tests do not explain |
| Graphs and impact analysis | Inferring structural relationships | Treats those relationships as evidence, not organizational truth |

### Spec-driven development

If you plan changes with Spec Kit, Kiro, or OpenSpec, use `preflight_change`
to check a proposal against existing decisions and `completion_check` to
review applicable obligations after implementation. Direct ingestion of
those tools' specs is planned.

See [Spec-driven development and ContractMesh](docs/spec-driven.md) and
[Contract obligations model](docs/obligations-model.md).

---

## Install

ContractMesh requires **Python 3.10 or newer**.

The recommended installation method is [`pipx`](https://pipx.pypa.io/), which installs the CLI in an isolated environment:

```bash
pipx install "contractmesh[mcp]"
```

The `mcp` extra installs the runtime required to:

- start the ContractMesh MCP server with `contractmesh mcp`;
- validate MCP support with `contractmesh self check`.

Verify the installation:

```bash
contractmesh --help
contractmesh self check
```

For an editable source installation, see [Develop ContractMesh](#develop-contractmesh).

---

## Use in your project

ContractMesh is initialized **inside the project that you want agents to understand**.

For example:

```bash
cd ~/projects/my-project
contractmesh init --here
```

`init --here` creates the ContractMesh workspace structure in the current
project: manifest, ignore files, empty knowledge directories, and `.gitignore`
updates. It does **not** add example code, tests, or demo contracts unless you
pass `--with-examples`.

In existing projects it also:

- sets `name` from the directory name (not `example-app`);
- reuses existing knowledge paths when found (for example `docs/adr`);
- prints candidate allowlist roots that are present but not yet included —
  without authorizing them automatically.

It does not move or copy your source code.

### 1. Initialize the workspace

```bash
contractmesh init --here
```

Use this once for each project. In an existing repository the default is
brownfield-safe (config + empty knowledge locations only).

For a local smoke scaffold with demo contracts and sample code:

```bash
contractmesh init --here --with-examples
```

The generated `contractmesh.yml` manifest defines what belongs to the workspace and what ContractMesh may index.

ContractMesh supports allowlist and denylist indexing policies.

New workspaces use an explicit allowlist by default. Denylist mode is available
only when deliberately configured.

A workspace without an explicit `index.mode` is invalid. In allowlist mode, at
least one `include` rule is required — ContractMesh fails closed instead of
falling back to broader indexing.

Review `contractmesh.yml` before indexing. Only the configured paths will be
analyzed or exposed through MCP. See the
[manifest reference](docs/manifest-reference.md).

### 2. Optionally generate knowledge drafts

```bash
contractmesh bootstrap --suggest
```

This step is optional.

It analyzes available project material and writes suggested knowledge into:

```text
.contractmesh/generated/bootstrap-suggestions/
```

Generated suggestions are **drafts**, not trusted engineering facts.

ContractMesh does not automatically promote them into canonical documentation. A human must review and move accepted content into locations such as:

```text
docs/contracts/
docs/adrs/
docs/known-gaps.md
```

You can skip bootstrap entirely and write the explicit knowledge manually.

### 3. Build the local index

```bash
contractmesh index
```

This indexes only paths allowed by the workspace policy (`index.mode` + `include` /
`exclude`) and `.contractmeshignore`, then builds the local retrieval index.

```bash
contractmesh index --show-policy
contractmesh index --explain src/example.py
```

The generated index is stored under:

```text
.contractmesh/index/
```

The index is local and should remain gitignored.

Run `contractmesh index` again after relevant source code or engineering documentation changes.

### 4. Inspect workspace status

```bash
contractmesh status
```

This reports the current state of the ContractMesh workspace and index.

Use it to confirm that the project was initialized and that indexed knowledge is available before connecting an agent.

### 5. Validate the workspace

```bash
contractmesh check
```

This validates the current project workspace.

It is intended to identify invalid configuration, missing required structures, and other conditions that could make retrieval unreliable.

Run it locally and in project CI when appropriate.

### 6. Start the MCP server

```bash
contractmesh mcp
```

This starts the ContractMesh MCP server for the current workspace.

The command remains running while an MCP client communicates with it. Configure Cursor, Claude Code, Gemini CLI, or another MCP-compatible client to launch this command from the project directory.

See [MCP client setup](docs/mcp-clients.md) for client-specific configuration.

### Keep the index current and guide your agent

After reviewing the workspace policy, enable either integration or both:

```bash
contractmesh agents init   # add a managed section to AGENTS.md
contractmesh hooks install # sync now and after local Git operations
contractmesh hooks status
```

The Git hooks run after commits, checkouts, merges and rewrites. The generated
instructions tell agents to run `contractmesh sync` before and after edits,
so uncommitted changes count too. A repeat sync reuses a healthy, unchanged
index for up to 24 hours. Existing custom hooks are preserved.

See [Workspace automation](docs/automation.md) for custom hooks, removal,
and how to use these commands without Git.

### Typical workflow

After the first setup, the normal flow is:

```bash
cd ~/projects/my-project

contractmesh sync
contractmesh status
contractmesh check
contractmesh mcp
```

`bootstrap --suggest` is not required on every run. Use it when you want ContractMesh to propose new knowledge drafts for human review.

---

## Trust model

ContractMesh can suggest knowledge, but only humans can confirm it.

| Knowledge class | Meaning |
|---|---|
| Explicit | Written or reviewed by humans and stored in a canonical knowledge location |
| Generated | Proposed by AI or automation and awaiting human review |
| Inferred | Derived from repository structure, search, graphs, embeddings, or mining |

The location of an artifact matters.

For example:

```text
.contractmesh/generated/
```

contains untrusted drafts, while reviewed contracts belong in:

```text
docs/contracts/
```

The promotion from generated draft to explicit engineering knowledge is a deliberate human action.

See:

- [Trust model](docs/trust-model.md)
- [Bootstrap with AI](docs/bootstrap-with-ai.md)

---

## Security and privacy

ContractMesh is **local-first**.

It does not require a cloud backend and does not upload your repository or index to a ContractMesh-hosted service.

Indexing is controlled by:

- `contractmesh.yml`;
- `.contractmeshignore`.

Default exclusions should cover common sensitive or irrelevant material such as secrets, cloud credentials, SSH keys, Terraform state, dependency directories, and build artifacts.

You remain responsible for reviewing the effective workspace scope.

### The index is the MCP security boundary

If a file is indexed, an authorized MCP client may be able to retrieve information from it.

Do not index files that should not be exposed to the agents using the workspace.

Before using ContractMesh in a sensitive repository:

1. review `contractmesh.yml`;
2. review `.contractmeshignore`;
3. build the index;
4. inspect the resulting workspace status;
5. validate the workspace with `contractmesh check`.

See [Security and privacy](docs/security-privacy.md) for the complete security model and enterprise guidance.

---

## Workspace layout

| Path | Purpose | Commit to Git? |
|---|---|---|
| `contractmesh.yml` | Workspace manifest and indexing scope | Yes |
| `.contractmeshignore` | Extra paths excluded from indexing | Yes |
| `index.mode` / `include` / `exclude` | Required index security policy (explicit allowlist by default) | Yes |
| `docs/contracts/` | Explicit engineering contracts | Yes |
| `docs/adrs/` | Architecture Decision Records | Yes |
| `docs/known-gaps.md` | Known limitations, debt, and incomplete work | Yes |
| `.contractmesh/index/` | Generated local retrieval index | No |
| `.contractmesh/generated/` | Generated drafts awaiting review | Usually no |
| `.contractmesh/mcp/` | Generated or local MCP configuration | Depends on configuration |

Canonical engineering knowledge should remain reviewable through the normal Git workflow.

Generated indexes and machine-local artifacts should remain outside version control.

---

## MCP tools

ContractMesh can be used by Cursor, Claude Code, Gemini CLI, and other MCP-compatible clients.

Core tools include:

| Tool | Purpose |
|---|---|
| `fetch_hits` | Retrieve relevant explicit knowledge and repository evidence |
| `impact_analysis` | Identify contracts, components, and knowledge related to a proposed change |
| `related_tests` | Find tests associated with retrieved knowledge or affected areas |
| `index_status` | Inspect index availability and workspace health |
| `preflight_change` | Review contracts, gaps, tests, and risk before editing (`symbol` / `paths` / `contract_ids`) |
| `completion_check` | Verify changed paths against contract obligations before marking done |
| `pr_impact` | Map a branch or pull-request diff to affected knowledge and tests |
| `documentation_impact` | Identify evidence-based documentation review targets |

The MCP client does not need direct knowledge of ContractMesh's internal index format. It interacts with the tools exposed by the local server.

See [MCP client setup](docs/mcp-clients.md) for configuration examples and the
complete tool surface, including optional flag-gated tools.

---

## Command reference

| Command | Run from | Purpose |
|---|---|---|
| `contractmesh init --here` | Project root | Initialize config + empty knowledge dirs (no demo content) |
| `contractmesh init --here --with-examples` | Empty/demo dir | Also copy scaffold example code, tests, and demo contracts |
| `contractmesh bootstrap --suggest` | Initialized project | Generate untrusted knowledge drafts for review |
| `contractmesh index` | Initialized project | Build or refresh the local retrieval index |
| `contractmesh sync [--force] [--quiet]` | Initialized project | Refresh the index when needed |
| `contractmesh hooks install` / `status` / `uninstall` | Git root | Manage local post-operation hooks |
| `contractmesh agents init` | Initialized project | Create or update the ContractMesh section of AGENTS.md |
| `contractmesh status` | Initialized project | Inspect workspace and index state |
| `contractmesh check` | Initialized project | Validate workspace configuration and knowledge structure |
| `contractmesh graph` | Initialized project | Export the indexed knowledge graph as JSON |
| `contractmesh mcp` | Initialized project | Start the MCP server for that workspace |
| `contractmesh doctor` | Any directory | Diagnose installation and workspace setup |
| `contractmesh doctor --symbols [--json]` | Indexed project | Inspect [pending and explained references](docs/retrieval-model.md#reviewing-symbol-references), evidence and linked tests |
| `contractmesh self check` | Any directory | Validate the installed ContractMesh package and optional MCP runtime |
| `contractmesh check --release` | ContractMesh source checkout | Run maintainer and release validation |

Start with `contractmesh doctor --symbols --pending` to see what needs
review. A missing local anchor can be expected. For example, a reference
to the Java type `Clock` may already be explained by an import. Listing
`Clock` explicitly in `related_anchors` still requires a destination.
Run `contractmesh doctor --symbols --explained --source configured` to
inspect project classifications. MCP clients can call `symbol_diagnostics()`
to see pending references.

A contract might use `Login` as a placeholder or say a page is absent.
ContractMesh [checks the context of each mention](docs/retrieval-model.md#context-before-linking)
before linking it to code. If a declaration matches a page described as
absent, `contractmesh doctor --symbols` flags it for review.

When two declarations share a name, ContractMesh checks imports in the
document's explicit anchors. Inspect the selection and its evidence with
`contractmesh doctor --symbols`. For a remaining tie, a
[document-scoped binding](docs/manifest-reference.md#symbol_bindings)
can point to one declaration, such as a specific Go interface method.

A backend contract and a React page can both mention `Clock`. If the
contract's explicit anchor imports `java.time.Clock`, the doctor shows
that file and line first. The icon import remains available under
`evidence_selection.alternatives` in `--json`. [Evidence scope and ties](docs/retrieval-model.md#choosing-evidence-for-a-document)
show how much the document tells you about the choice.

For Go, `impact_analysis(symbol="ClearQueue")` can show where
`ClearQueue` calls `os.RemoveAll` and which contract describes the
`queue-clear` operation. Review [local usage suggestions](docs/retrieval-model.md#local-usage-suggestions)
under `local_usages`. They keep the external declaration separate from
the local code that uses it.

When a name belongs to another system, add a [document-scoped classification](docs/manifest-reference.md#symbol_rules)
to explain it. Run `contractmesh sync` and `contractmesh doctor --symbols`
to compare configured decisions with automatic evidence.

For the full CLI syntax:

```bash
contractmesh --help
contractmesh <command> --help
```

Examples:

```bash
contractmesh init --help
contractmesh bootstrap --help
contractmesh index --help
```

---

## Learn more

- [Architecture](docs/architecture.md)
- [Documentation index](docs/README.md)
- [Trust model](docs/trust-model.md)
- [Spec-driven development](docs/spec-driven.md)
- [Bootstrap with AI](docs/bootstrap-with-ai.md)
- [Manifest reference](docs/manifest-reference.md)
- [Retrieval model](docs/retrieval-model.md)
- [MCP client setup](docs/mcp-clients.md)
- [Security and privacy](docs/security-privacy.md)
- [Contributing](CONTRIBUTING.md)
- [Roadmap](ROADMAP.md)
- [Release notes](RELEASE_NOTES.md)

---

## Develop ContractMesh

Clone the ContractMesh source repository:

```bash
git clone https://github.com/fabiodepin/contractmesh.git
cd contractmesh
```

Create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install the project in editable mode with MCP support:

```bash
python -m pip install -e ".[mcp]"
```

Validate the source installation:

```bash
contractmesh self check
```

Run a targeted unit test while developing:

```bash
python3 -m unittest scripts.lib.test_fetch_hits
```

See [Contributing](CONTRIBUTING.md) for the development workflow and use the
release validation command below for the complete maintained check set.

### Release validation

The following command is intended only for maintainers and CI operating from a ContractMesh source checkout:

```bash
contractmesh check --release
```

It is not a replacement for `contractmesh check` and is not intended for ordinary project workspaces or isolated `pipx` installations.

| Command | Scope |
|---|---|
| `contractmesh self check` | Installed ContractMesh package and MCP dependencies |
| `contractmesh check` | The user's current ContractMesh workspace |
| `contractmesh check --release` | ContractMesh source tree and release requirements |

---

## Roadmap

ContractMesh evolves from a local explicit-knowledge foundation toward stronger trust, structural analysis, drift detection, and knowledge evolution.

Current roadmap themes:

- **Foundation:** maintain a reliable CLI, workspace model, local index, retrieval, and MCP baseline;
- **Adoption:** help teams discover and draft missing engineering knowledge;
- **Trust and structure:** strengthen governance, provenance, structural evidence, and indexing boundaries;
- **Drift and evolution:** identify divergence between implementation and explicit knowledge;
- **Advanced retrieval:** improve impact analysis and knowledge-aware agent workflows.

The roadmap marks each capability as available, improving, or planned. Themes do
not map one-to-one to release numbers.

See [ROADMAP.md](ROADMAP.md) for the current scope and release status.

---

## License

ContractMesh is available under the Apache License 2.0.

See [LICENSE](LICENSE).