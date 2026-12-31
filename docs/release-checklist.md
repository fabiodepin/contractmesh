# Release checklist

Use this checklist before tagging a ContractMesh release.

## Automated checks

[checks.yml](../.github/workflows/checks.yml) runs on pushes and pull requests.
[publish.yml](../.github/workflows/publish.yml) calls the same workflow on the
release commit. A manual run of `publish.yml` validates the selected ref and
retains the artifacts without publishing them.

| Job | What it verifies |
|---|---|
| `contractmesh` | Source installation, release suite, CLI tests, MCP retrieval and preflight |
| `distributions` | Release tag when present, versions, release notes, privacy checks, rendered PyPI description and strict Twine checks on both archives |
| `install` | Source archive on Python 3.10, wheel with MCP on Python 3.11 and 3.12, and upgrade from the previous PyPI release on Python 3.11 |

The installation jobs use temporary workspaces outside the checkout. They
exercise both templates, check ignore rules and verify the installed version.
The wheel tests start the MCP server over stdio and compare its answers with
the CLI for Git evidence, a cited draft, spec validation and promotion review.
An example PR keeps a limit at 40 and passes. Raising it to 80 in both the
spec and code must flag two conflicts and exit with status 1 in strict mode.

Both the wheel and upgrade tests compare CLI and MCP preflight responses.
A contract linked to a Java OpenAPI label must outrank a competing document
for the exact label, reversed words and an inserted connector. A negated
query must lose that bonus. The tests resolve the cited passage and verify
that partial documentation keeps its trust level.

The upgrade job creates these inputs with the previous release. It tests
the migrated index before editing the workspace again. A compound product
name alone must leave the login review inactive. A separate login mention
or explicit category must still require review. Both jobs also compare a
cited plan review, require a fresh assessment of an edited file and verify
that previewing a decision leaves no record.

Only a published GitHub Release can send the tested artifacts to PyPI.
The publishing job waits for all checks and never rebuilds the packages.

## Version and release notes

- Match `VERSION`, `project.version` in `pyproject.toml` and
  `contractmesh.__version__` in `contractmesh/__init__.py`.
- Update `RELEASE_NOTES.md` with the changes and any upgrade steps.
  Keep the current and previous published versions first, in descending
  order, with headings of the form `## vX.Y.Z`. The upgrade job installs
  the second version from PyPI so reruns use the same baseline.

## Build and validate

In a clean checkout, activate the development environment and run these
checks from the repository root.

```bash
python -m pip install build twine 'readme-renderer[md]' "tomli; python_version < '3.11'"
contractmesh check --release
python -m unittest scripts.lib.test_cli
bash scripts/test-mcp-workspace-knowledge.sh
bash scripts/test-preflight-smoke.sh
python -m build
python -m scripts.check_distributions
python -m twine check --strict dist/*
```

The build must produce exactly one wheel and one source archive in a clean
`dist/` directory. `setup.py` expands README links for PyPI using the release tag.
The checks verify the linked files and Markdown headings against the checkout.
Verify the public URLs after pushing the tag.

To repeat the CI installation checks, activate the matching Python version
and run the corresponding command. Each command uses a fresh virtual environment.

```bash
bash scripts/test-installed-distribution.sh sdist    # Python 3.10
bash scripts/test-installed-distribution.sh wheel    # Python 3.11 or 3.12
bash scripts/test-installed-distribution.sh upgrade  # Python 3.11, requires PyPI access
```

The upgrade test customizes and indexes a workspace with the previous wheel,
installs the candidate wheel in place and runs `sync` twice. It verifies that
the policy, ignore file and edited contract survive byte for byte, that the
new index preserves public document and chunk IDs, and that the second sync
leaves it stable. MCP then checks the index and queries the existing contract.

### Privacy before artifact upload

[The privacy checks](../scripts/release_privacy.py) inspect archive paths and
contents, including `METADATA` and `PKG-INFO`, plus top-level Markdown,
`docs/`, `prompts/` and `.github/`. They reject known private labels, home
paths, selected credential patterns and local state files. Diagnostics use
entry numbers to avoid printing matched content. Keep private examples out
of tests and logs. A fingerprint only catches known labels and can be
guessed, so review new examples manually.

Review changed GIFs visually for private details, then update `REVIEWED_GIFS`
using `shasum -a 256 docs/assets/*.gif`. CI checks the reviewed bytes and
cannot read text inside animation frames.

### Optional pipx check

Use a separate pipx home to keep the current installation intact. In a
Bash subshell, run the following from the source checkout.

```bash
(
  set -eu
  tmp=$(mktemp -d)
  export PIPX_HOME="$tmp/pipx" PIPX_BIN_DIR="$tmp/bin" PIPX_MAN_DIR="$tmp/man"
  export PATH="$PIPX_BIN_DIR:$PATH"
  wheel="$PWD/dist/contractmesh-$(cat VERSION)-py3-none-any.whl"
  pipx install "$wheel[mcp]"
  cd "$tmp"
  contractmesh self check
  mkdir demo
  cd demo
  contractmesh init --here --with-examples
  test -f .contractmeshignore
  contractmesh sync
  contractmesh check
  contractmesh doctor --symbols --pending
  echo "Test environment left in $tmp"
)
```

### Further checks

- Run individual checks when debugging failures:
  - `python3 -m unittest scripts.lib.test_fetch_hits`
  - `python3 -m unittest scripts.lib.test_preflight_change`
  - `python3 -m unittest scripts.lib.test_obligations`
  - `python3 -m unittest scripts.lib.test_mcp_completion_check`
  - `python3 -m unittest scripts.lib.test_change_bindings`
  - `python3 -m unittest scripts.lib.test_documentation_impact_bindings`
  - `python3 -m unittest scripts.lib.test_vue_structural_anchors`
- Run CLI smoke checks:
  - `contractmesh --help`
  - `contractmesh self check`
  - `contractmesh graph` (with `CONTRACTMESH_WORKSPACE` pointing at fixture)

## Documentation and security

- Confirm `.contractmeshignore` excludes project-specific sensitive paths.
- Confirm the fixture impact question works:
  - `What changes if ExampleService greeting rules change?`
- Review `README.md`.
- Review `docs/mcp-clients.md`.
- Review `docs/security-privacy.md`.
- Ensure generated files under `.contractmesh/` are not committed.
- Search for obsolete public-surface references such as `docs/generated`,
  `scripts/repos.conf`, `templates/demo`, and `contractmesh demo`; historical
  mentions in `RELEASE_NOTES.md` are expected.

## Publish

- Create a signed or annotated tag matching `VERSION`, for example:
  - `git tag -a "v$(tr -d '[:space:]' < VERSION)" -m "ContractMesh v$(tr -d '[:space:]' < VERSION)"`
- Confirm the tag checks pass before publishing the GitHub Release. The
  `publish` job uses the `pypi` environment and Trusted Publishing (OIDC).
- One-time: configure the pending trusted publisher on PyPI for owner
  `fabiodepin`, project `contractmesh`, workflow `publish.yml`, environment
  `pypi`, and create the matching GitHub Environment.
- After publish, verify:
  - `pipx install "contractmesh[mcp]"`
  - `contractmesh --help`
  - `contractmesh self check`
