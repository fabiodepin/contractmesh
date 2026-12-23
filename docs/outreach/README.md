# ContractMesh 0.4.0 directory submissions

## Free submissions

1. [MCPServers.org](https://mcpservers.org/submit) accepts submissions for [wong2](https://github.com/wong2/awesome-mcp-servers). Search for an existing listing first. Choose Free, use a maintainer contact email, leave remote support unchecked and omit the registry name until published.
2. [Glama](https://glama.ai/mcp/servers/fabiodepin/contractmesh) already lists the project. Check the tool list against the release before requesting updates.
3. [punkpeye](https://github.com/punkpeye/awesome-mcp-servers/blob/main/CONTRIBUTING.md) requires a public backlink. Confirm the Glama link is visible in the [published README](https://github.com/fabiodepin/contractmesh#mcp-setup) before opening the PR below.

## Directory fields

- Name — ContractMesh
- Repository — https://github.com/fabiodepin/contractmesh
- Package — https://pypi.org/project/contractmesh/0.4.0/
- Category — Developer Tools
- Tags — code-intelligence, testing, architecture, local-first, python
- Transport — stdio
- License — Apache-2.0

**Short description**

Help coding agents check specs and pull requests against behavioral contracts and tests.

**Full description**

Which business rule could this change break, and which test covers it? ContractMesh is a local MCP server that connects code, behavioral contracts, architecture decisions, known gaps and regression tests.

Starting with an undocumented codebase? ContractMesh groups code, tests and local Git history so your coding agent can draft rules with line citations. Your team reviews the drafts. Proposals, generated text and inferred links stay distinct from confirmed rules.

Check Spec Kit, Kiro and OpenSpec proposals before implementation. Before a pull request merges, review affected contracts and suggested regression tests. The index stays local. Your MCP client's data settings govern what it sends to a model.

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

## Pull request for punkpeye

Apply [the patch](punkpeye.patch) on a new branch in a current fork of awesome-mcp-servers. Check for duplicates and review the single new line under Developer Tools, sorted by repository owner. If the surrounding entries changed, insert the added line manually without the leading plus sign.

**Title**

Add fabiodepin/contractmesh to Developer Tools

**Body**

Adds [ContractMesh](https://github.com/fabiodepin/contractmesh), a Python MCP server that runs locally over stdio. It helps coding agents trace behavioral rules to code and tests, review proposed specs and identify regression tests for a pull request.

The [demo](https://github.com/fabiodepin/contractmesh#try-the-demo) includes a sample workspace. The [MCP setup section](https://github.com/fabiodepin/contractmesh#mcp-setup) links back to the [Glama listing](https://glama.ai/mcp/servers/fabiodepin/contractmesh).

## Other channels

- [Official MCP Registry](https://modelcontextprotocol.io/registry/package-types) replaces the community list in [modelcontextprotocol/servers](https://github.com/modelcontextprotocol/servers). The PyPI 0.4.0 description lacks the ownership marker. After the next release, verify that PyPI contains `mcp-name: io.github.fabiodepin/contractmesh`. Use that exact name in server.json. Test a clean launch with the MCP extra and a user-supplied workspace before publishing.
- [PulseMCP](https://www.pulsemcp.com/submit) has paused submissions and plans to import Registry entries when it resumes.
- [Smithery](https://smithery.ai/) needs a confirmed publishing path for local stdio. Do not supply a repository URL as a remote MCP endpoint.
- [MCP.so](https://mcp.so/Submit?type=server) advertises paid publication. Skip for a free campaign.

## Launch post

51 messages sent to 10 destinations. Which limit did the test exercise?

In one of our examples, 510 deliveries exceeded the delivery cap, but 51 messages stayed well below the 500-message cap. Our coding agent flagged the message rule for a separate check.

That's the idea behind ContractMesh 0.4.0. Start with existing tests, draft behavioral rules with line citations, then check new specs and pull requests against the rules your team confirms.

Try the local demo and tell us which rule in your project is hardest to trace back to a test.

https://github.com/fabiodepin/contractmesh#try-the-demo
