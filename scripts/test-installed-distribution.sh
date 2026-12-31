#!/usr/bin/env bash
# Smoke-test a local release artifact without importing the source checkout.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
version="$(cat "$root/VERSION")"
case "${1:-}" in
  wheel|upgrade) artifact="$root/dist/contractmesh-$version-py3-none-any.whl[mcp]" ;;
  sdist) artifact="$root/dist/contractmesh-$version.tar.gz" ;;
  *) echo "Expected wheel, sdist or upgrade" >&2; exit 2 ;;
esac

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
unset PYTHONPATH CONTRACTMESH_WORKSPACE CONTRACTMESH_TOOL_ROOT WORKSPACE_ROOT
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY
python -m venv "$tmp/venv"
export PATH="$tmp/venv/bin:$PATH"
cd "$tmp"
if [[ "$1" == upgrade ]]; then
  # Use the preceding release, even when rerunning a tag after publication.
  previous="$(python -I - "$root/RELEASE_NOTES.md" "$version" <<'PY'
import re
import sys
from pathlib import Path

notes = Path(sys.argv[1]).read_text(encoding="utf-8")
versions = re.findall(r"^## v(\d+\.\d+\.\d+)$", notes, re.M)
if len(versions) < 2 or versions[0] != sys.argv[2]:
    sys.exit("Expected current and previous release headings in RELEASE_NOTES.md")
if tuple(map(int, versions[1].split("."))) >= tuple(map(int, versions[0].split("."))):
    sys.exit("Expected an older version for the upgrade test")
print(versions[1])
PY
)"
  python -m pip install --only-binary contractmesh "contractmesh[mcp]==$previous"
  echo "Testing upgrade from $previous to $version"
  mkdir basic
  (
    cd basic
    contractmesh init --here --template basic --with-examples
    sed 's/^name: .*/name: custom-app/' contractmesh.yml > custom.yml
    grep -qx 'name: custom-app' custom.yml
    mv custom.yml contractmesh.yml
    printf '\nsrc/ignored.py\n' >> .contractmeshignore
    printf 'class IgnoredService: pass\n' > src/ignored.py
    printf '\nProject-specific decision.\n' >> docs/contracts/example-contract.md
    # Seed the old index so a later fixture edit cannot mask a missed rebuild.
    (cd .. && python -I "$root/scripts/check_installed.py" prepare)
    contractmesh sync
    test -s .contractmesh/index/search-index.local.json
    mkdir -p ../before-upgrade/.contractmesh
    cp -R .contractmesh/index ../before-upgrade/.contractmesh/
    cp contractmesh.yml .contractmeshignore docs/contracts/example-contract.md ..
  )
fi
python -m pip install --upgrade "$artifact"
python -m pip check
python -I - "$version" <<'PY'
from importlib.metadata import version
from pathlib import Path
import sys
import contractmesh

expected = sys.argv[1]
reported = contractmesh.__version__
installed = version("contractmesh")
if not Path(contractmesh.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
    sys.exit("Expected ContractMesh to load from the isolated installation")
if expected != reported or expected != installed:
    sys.exit(f"Expected {expected}, module reports {reported}, metadata reports {installed}")
print(f"Testing {installed} from {contractmesh.__file__}")
PY

contractmesh --help > /dev/null
if [[ "$1" != sdist ]]; then
  contractmesh self check
fi
for template in basic monorepo; do
  (
    if [[ "$1" == upgrade && "$template" == basic ]]; then
      cd basic
    else
      mkdir "$template"
      cd "$template"
      contractmesh init --here --template "$template" --with-examples
      cmp .contractmeshignore "$root/contractmesh/templates/$template/.contractmeshignore"
    fi
    contractmesh sync
    contractmesh check
    contractmesh doctor --symbols --pending
    if [[ "$1" == upgrade && "$template" == basic ]]; then
      cmp contractmesh.yml ../contractmesh.yml
      cmp .contractmeshignore ../.contractmeshignore
      cmp docs/contracts/example-contract.md ../example-contract.md
      cp .contractmesh/index/search-index.local.json ../after-upgrade.json
      contractmesh sync
      cmp .contractmesh/index/search-index.local.json ../after-upgrade.json
    fi
  )
done

if [[ "$1" != sdist ]]; then
  python -I "$root/scripts/check_installed.py" "$1"
fi
