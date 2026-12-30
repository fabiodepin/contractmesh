# ContractMesh project and MCP directory descriptions

Use these drafts for the local CLI and stdio MCP server. Verify the release
and each listing before updating public copy. Keep publication separate from
the review of these drafts.

## GitHub About

Help coding agents check your team's rules before they edit code. Find relevant contracts, architecture decisions and regression tests with a local CLI and MCP server.

## Official MCP Registry

Help coding agents check contracts, architecture decisions and tests before editing code.

Keep the description within 100 characters. Check the [existing server](https://registry.modelcontextprotocol.io/v0.1/servers?search=contractmesh)
under `io.github.fabiodepin/contractmesh`. Preserve the matching `mcp-name`
marker in the PyPI description. Use the published package version for the
server, the PyPI package and the `contractmesh[mcp]` runtime argument.

## Glama

ContractMesh helps coding agents consult contracts and ADRs before editing code, flag conflicts in the plan and find regression tests.

Use the [existing listing](https://glama.ai/mcp/servers/fabiodepin/contractmesh).
The repository's `glama.json` identifies maintainers. Check the tools in the
published release before describing them in the catalog.

## Directory fields

- Name — ContractMesh
- Repository — https://github.com/fabiodepin/contractmesh
- Package — https://pypi.org/project/contractmesh/
- Registry name — `io.github.fabiodepin/contractmesh`
- Category — Developer Tools
- Tags — code-intelligence, testing, architecture, local-first, python
- Transport — stdio
- License — Apache-2.0

**Short description**

Help coding agents find project rules and regression tests before editing code.

**Full description**

ContractMesh helps coding agents check your team's decisions before editing code. It links source files to Markdown contracts, architecture decision records, known gaps and tests in a local index.

Suppose a request calls for 1,000 products and the API contract limits each page to 500. The agent can cite that rule and propose fetching two pages before anyone changes the API. If a decision is missing, the agent can draft a rule from code, tests and local Git history for your team to review.

Use the local CLI or MCP server to check Spec Kit, Kiro and OpenSpec proposals. After editing, check obligations on the changed files and run the suggested tests. At PR review, compare the change with the target branch's rules. The MCP client controls what it sends to its model provider.

**Setup**

With Python 3.10+ and pipx, run these commands from the project root. Skip initialization if contractmesh.yml already exists.

```sh
pipx install "contractmesh[mcp]"
contractmesh self check
contractmesh init --here
contractmesh index --show-policy
```

Review included paths before running `contractmesh sync`. Replace the workspace path below or [generate client settings](../mcp-clients.md).

```json
{
  "command": "contractmesh",
  "args": ["--workspace", "/absolute/path/to/project", "mcp"]
}
```

## Awesome MCP Servers

Check [PR #24622](https://github.com/punkpeye/awesome-mcp-servers/pull/24622)
before making changes. The [patch](punkpeye.patch) updates the existing
entry on the PR branch. Recheck the surrounding lines if the branch changes.
Keep the Glama badge and the backlink in the project README.

**Title**

Add fabiodepin/contractmesh to Developer Tools

**Body**

[ContractMesh](https://github.com/fabiodepin/contractmesh) helps coding agents find contracts, architecture decisions and regression tests before editing code. The Python server runs locally over stdio. Agents can cite the decision that constrains a plan and check the changed files afterward.

The [demo](https://github.com/fabiodepin/contractmesh#try-the-demo) includes a sample workspace. The [MCP setup section](https://github.com/fabiodepin/contractmesh#mcp-setup) links back to the [Glama listing](https://glama.ai/mcp/servers/fabiodepin/contractmesh).

## Other channels

- Check [MCPServers.org](https://mcpservers.org/) and [wong2](https://github.com/wong2/awesome-mcp-servers) for an existing entry before preparing an update. Use the directory fields above where supported.
- For [PulseMCP](https://www.pulsemcp.com/), [Smithery](https://smithery.ai/) and [MCP.so](https://mcp.so/), verify the current listing, support for local stdio and submission terms first. Use the repository URL only as a source link.

## Archived launch copy for 0.4.0

51 messages sent to 10 destinations. Which limit did the test exercise?

In one of our examples, 510 deliveries exceeded the delivery cap, but 51 messages stayed well below the 500-message cap. Our coding agent flagged the message rule for a separate check.

That's the idea behind ContractMesh 0.4.0. Start with existing tests, draft behavioral rules with line citations, then check new specs and pull requests against the rules your team confirms.

Try the local demo and tell us which rule in your project is hardest to trace back to a test.

https://github.com/fabiodepin/contractmesh#try-the-demo
