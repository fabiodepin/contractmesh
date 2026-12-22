"""Run with `python -m scripts.check_distributions` after building the release."""

import re
import tarfile
import unittest
import zipfile
from email import message_from_bytes
from pathlib import Path

from contractmesh import __version__

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
NAME = f"contractmesh-{VERSION}"


class DistributionTests(unittest.TestCase):
    def check_metadata(self, data: bytes) -> None:
        metadata = message_from_bytes(data)
        self.assertEqual(metadata["Version"], VERSION)
        self.assertEqual(metadata["Description-Content-Type"], "text/markdown")
        description = metadata.get_payload(decode=True).decode("utf-8")
        links = re.findall(r"\]\(([^\s)]+)\)", description)
        for link in links:
            self.assertTrue(link.startswith(("https://", "#")), link)
        for gif in ("mailplatform.gif", "preflight.gif"):
            self.assertIn(
                f"https://raw.githubusercontent.com/fabiodepin/contractmesh/v{VERSION}/docs/assets/{gif}",
                links,
            )

    def test_versions_and_description(self) -> None:
        self.assertEqual(__version__, VERSION)
        with zipfile.ZipFile(ROOT / "dist" / f"{NAME}-py3-none-any.whl") as wheel:
            self.check_metadata(wheel.read(f"{NAME}.dist-info/METADATA"))
        with tarfile.open(ROOT / "dist" / f"{NAME}.tar.gz") as sdist:
            self.check_metadata(sdist.extractfile(f"{NAME}/PKG-INFO").read())

    def test_ignore_files(self) -> None:
        with (
            zipfile.ZipFile(ROOT / "dist" / f"{NAME}-py3-none-any.whl") as wheel,
            tarfile.open(ROOT / "dist" / f"{NAME}.tar.gz") as sdist,
        ):
            for template in ("basic", "monorepo"):
                path = f"contractmesh/templates/{template}/.contractmeshignore"
                expected = (ROOT / path).read_bytes()
                self.assertEqual(wheel.read(path), expected)
                self.assertEqual(sdist.extractfile(f"{NAME}/{path}").read(), expected)


if __name__ == "__main__":
    unittest.main()
