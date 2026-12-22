"""Keep checkout links local and point the PyPI description at this release."""

import re
from pathlib import Path

from setuptools import setup

ROOT = Path(__file__).parent
TAG = "v" + (ROOT / "VERSION").read_text(encoding="utf-8").strip()
REPO = "fabiodepin/contractmesh"


def release_link(match: re.Match[str]) -> str:
    target = match.group(1)
    if target.startswith("docs/assets/"):
        return f"](https://raw.githubusercontent.com/{REPO}/{TAG}/{target})"
    return f"](https://github.com/{REPO}/blob/{TAG}/{target})"


# Rewrite inline file links (including the outer link of the license badge).
# Preserve same-page fragments and URLs that already have a scheme.
readme = (ROOT / "README.md").read_text(encoding="utf-8")
setup(
    long_description=re.sub(r"\]\((?!#|[a-zA-Z][\w+.-]*:)([^\s)]+)\)", release_link, readme),
    long_description_content_type="text/markdown",
)
