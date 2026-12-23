"""Synthetic privacy regressions for the public release checks."""

import hashlib
import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from scripts import release_privacy as privacy


class ReleasePrivacyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.wheel = self.root / "release.whl"
        self.sdist = self.root / "release.tar.gz"
        example = b"hiddenbrand"
        labels = ((len(example), hashlib.sha256(example).digest()),)
        patcher = patch.object(privacy, "PRIVATE_LABELS", labels)
        patcher.start()
        self.addCleanup(patcher.stop)

    def archives(self, *, name="app/.contractmeshignore", metadata=b"Project A", info=b"Project B"):
        with zipfile.ZipFile(self.wheel, "w") as wheel:
            wheel.writestr(name, b"secrets/**")
            wheel.writestr("app.dist-info/METADATA", metadata)
        with tarfile.open(self.sdist, "w:gz") as sdist:
            item = tarfile.TarInfo("app/PKG-INFO")
            item.size = len(info)
            sdist.addfile(item, io.BytesIO(info))

    def test_anonymized_metadata_and_ignore_template_pass(self):
        self.archives()
        privacy.check_archives(self.wheel, self.sdist)

    def test_detects_both_metadata_payloads_and_redacts_names(self):
        for field, kind in (("name", "wheel"), ("metadata", "wheel"), ("info", "sdist")):
            with self.subTest(field=field):
                value = "prefix-Hidden%20BRAND-data"
                self.archives(**{field: value if field == "name" else value.encode()})
                with self.assertRaisesRegex(ValueError, f"{kind} entry .*private project") as exc:
                    privacy.check_archives(self.wheel, self.sdist)
                self.assertNotIn("Hidden", str(exc.exception))

    def test_local_files_do_not_ship(self):
        for name in ("app/.env.prod", "app/.git/config", "app/.contractmesh/index/data.json"):
            with self.subTest(name=name):
                self.archives(name=name)
                with self.assertRaisesRegex(ValueError, "unexpected local file"):
                    privacy.check_archives(self.wheel, self.sdist)

    def test_home_paths_and_credentials_are_redacted(self):
        for data in (b"/Users/example/project", b"/home/example/project",
                     rb"C:\\Users\\example\\project", b"pypi-" + b"a" * 40):
            with self.assertRaisesRegex(ValueError, "home path|credential") as exc:
                privacy.check_text(data, "test")
            self.assertNotIn(data.decode(), str(exc.exception))

    def test_checks_public_files_outside_the_archives(self):
        for name in ("RELEASE_NOTES.md", "docs/example.svg", "prompts/example.md", ".github/issue.md"):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"hidden_Brand")
            with self.assertRaisesRegex(ValueError, "private project"):
                privacy.check_documents(self.root)
            path.unlink()

    def test_modified_and_new_animations_require_review(self):
        path = self.root / "docs/demo.gif"
        path.parent.mkdir()
        path.write_bytes(b"GIF89a")
        with self.assertRaisesRegex(ValueError, "visual review"):
            privacy.check_documents(self.root)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with patch.object(privacy, "REVIEWED_GIFS", {path.name: digest}):
            privacy.check_documents(self.root)
            path.write_bytes(b"GIF89a modified")
            with self.assertRaisesRegex(ValueError, "visual review"):
                privacy.check_documents(self.root)
