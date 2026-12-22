# Release checklist

Use this checklist before tagging a ContractMesh release.

> **Audience:** ContractMesh maintainers. This is not a workspace setup guide.

## Version and release notes

- Match `VERSION`, `project.version` in `pyproject.toml` and
  `contractmesh.__version__` in `contractmesh/__init__.py`.
- Update `RELEASE_NOTES.md` with the changes and any upgrade steps.

## Build and validate

In a clean checkout, activate the development environment and run these
checks from the repository root.

```bash
python -m pip install build twine
contractmesh check --release
python -m unittest scripts.lib.test_cli
bash scripts/test-mcp-workspace-knowledge.sh
bash scripts/test-preflight-smoke.sh
python -m build
python -m twine check --strict dist/*
python -m scripts.check_distributions
```

The last command checks the current wheel and source distribution for the
expected version, Markdown links, GIF URLs and both template ignore files.
`setup.py` expands README links for PyPI using the release tag. Check that
the linked paths exist in the release commit, then verify the public URLs
after pushing the tag.

### Test the installed wheel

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
- Create a GitHub Release for that tag. `.github/workflows/publish.yml` builds
  the wheel/sdist and uploads to PyPI via Trusted Publishing (OIDC).
- One-time: configure the pending trusted publisher on PyPI for owner
  `fabiodepin`, project `contractmesh`, workflow `publish.yml`, environment
  `pypi`, and create the matching GitHub Environment.
- After publish, verify:
  - `pipx install "contractmesh[mcp]"`
  - `contractmesh --help`
  - `contractmesh self check`
