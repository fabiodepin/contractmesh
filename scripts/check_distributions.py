"""Run with `python -m scripts.check_distributions` after building the release."""

import re
import tarfile
import unittest
import zipfile
from email import message_from_bytes
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

from readme_renderer.markdown import render

from contractmesh import __version__
from scripts.release_privacy import check_archives, check_documents

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
NAME = f"contractmesh-{VERSION}"
REPO = "fabiodepin/contractmesh"
BLOB = f"https://github.com/{REPO}/blob/"
RAW = f"https://raw.githubusercontent.com/{REPO}/"
WHEEL = ROOT / "dist" / f"{NAME}-py3-none-any.whl"
SDIST = ROOT / "dist" / f"{NAME}.tar.gz"


@cache
def document_anchors(path: Path) -> set[str]:
    html = render(path.read_text(encoding="utf-8"))
    return set(re.findall(r' id="(?:user-content-)?([^"]+)"', html))


class DistributionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Reject private content before other assertions can print it.
        check_documents(ROOT)
        check_archives(WHEEL, SDIST)

    def test_source_version(self) -> None:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(project["project"]["version"], VERSION)
        self.assertEqual(__version__, VERSION)
        notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
        sections = re.split(r"^## ", notes, flags=re.MULTILINE)
        current = [part for part in sections if part.startswith(f"v{VERSION}\n")]
        self.assertEqual(len(current), 1, f"Expected one release notes section for v{VERSION}")
        self.assertTrue(current[0].partition("\n")[2].strip(), "Empty release notes")

    def check_description(self, description: str) -> None:
        html = render(description)
        self.assertTrue(html, "PyPI Markdown rendering failed")
        ids = set(re.findall(r' id="([^"]+)"', html))
        images = set(re.findall(r'<img [^>]*src="([^"]+)"', html))
        links = re.findall(r'(?:href|src)="([^"]+)"', html)
        for link in links:
            self.assertTrue(link.startswith(("https://", "#")), link)
            if link.startswith("#"):
                self.assertIn(link[1:], ids, link)
            if link.startswith((BLOB, RAW)):
                prefix = RAW if link.startswith(RAW) else BLOB
                release = f"{prefix}v{VERSION}/"
                self.assertTrue(link.startswith(release), link)
                target = urlsplit(link.removeprefix(release))
                path = (ROOT / target.path).resolve()
                self.assertTrue(path.is_relative_to(ROOT) and path.is_file(), link)
                if target.fragment and path.suffix == ".md":
                    self.assertIn(target.fragment, document_anchors(path), link)
        for gif in ("bootstrap.gif", "spec-to-pr.gif", "symbol-review.gif", "preflight.gif"):
            url = f"{RAW}v{VERSION}/docs/assets/{gif}"
            self.assertIn(url, images, f"Missing image {url}")

    def check_metadata(self, data: bytes) -> None:
        metadata = message_from_bytes(data)
        self.assertEqual(metadata["Name"], "contractmesh")
        self.assertEqual(metadata["Version"], VERSION)
        self.assertEqual(metadata["Description-Content-Type"], "text/markdown")
        self.check_description(metadata.get_payload(decode=True).decode("utf-8"))

    def test_versions_and_description(self) -> None:
        with zipfile.ZipFile(WHEEL) as wheel:
            self.check_metadata(wheel.read(f"{NAME}.dist-info/METADATA"))
        with tarfile.open(SDIST) as sdist:
            self.check_metadata(sdist.extractfile(f"{NAME}/PKG-INFO").read())

    def test_demo_and_integrations(self) -> None:
        resources = (
            "contractmesh/cli/demo.py",
            "contractmesh/templates/spec-kit/extension.yml",
            "contractmesh/templates/spec-kit/commands/decisions.md",
            "contractmesh/templates/skills/contractmesh-decisions/SKILL.md",
        )
        with zipfile.ZipFile(WHEEL) as wheel, tarfile.open(SDIST) as sdist:
            for path in resources:
                expected = (ROOT / path).read_bytes()
                self.assertEqual(wheel.read(path), expected)
                self.assertEqual(sdist.extractfile(f"{NAME}/{path}").read(), expected)

    def test_ignore_files(self) -> None:
        with (
            zipfile.ZipFile(WHEEL) as wheel,
            tarfile.open(SDIST) as sdist,
        ):
            for template in ("basic", "monorepo"):
                path = f"contractmesh/templates/{template}/.contractmeshignore"
                expected = (ROOT / path).read_bytes()
                self.assertEqual(wheel.read(path), expected)
                self.assertEqual(sdist.extractfile(f"{NAME}/{path}").read(), expected)


if __name__ == "__main__":
    unittest.main()
