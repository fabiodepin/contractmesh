"""Static recognition of common terminal edits, with no command execution."""
from pathlib import Path
import shlex
import unittest

from contractmesh.engine.shell_writes import shell_writes


class ShellWriteTests(unittest.TestCase):
    root = Path("/project")

    def targets(self, command, **extra):
        return shell_writes(self.root, self.root, {"command": command, **extra})

    def test_redirects_and_here_document_contents(self):
        command = ("cat >'src/a b.ts' <<'EOF'\nrm x\nfoo > z\nEOF\n"
                   "echo x >>docs/a.md; git status --short 2>/dev/null")
        self.assertEqual(self.targets(command), ("docs/a.md", "src/a b.ts"))
        self.assertEqual(self.targets("echo hi | tee -a a b >/dev/null"), ("a", "b"))

    def test_sed_variants_and_stderr(self):
        for cmd in ("sed -i '' '2d' src/a 2>/dev/null || true",
                    "sed -i.bak 's/old/new/' src/a", "sed -i -e 's/x/y/' src/a",
                    "sed -i '' '/x/a\\\n    <label />\n' src/a",
                    "sed --in-place 's/a/b/' src/a && git diff"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.targets(cmd), ("src/a",))

    def test_perl_in_place_edits(self):
        self.assertEqual(self.targets("perl -pi -e 's/old/new/' README.md"), ("README.md",))
        self.assertEqual(self.targets("perl -i -pe 's/old/new/' a 'dir/b c'"), ("a", "dir/b c"))
        self.assertEqual(self.targets("perl -pe 's/old/new/' README.md"), ())

    def test_quoted_operators_are_arguments(self):
        for cmd in ("rg '>' README.md", 'echo ">>"', r"rg \> README.md", "rg '|' README.md"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.targets(cmd), ())
        self.assertEqual(self.targets("rg '<<' README.md\necho '>' >readme.txt"), ("readme.txt",))

    def test_python_literal_writes_and_wrapped_commands(self):
        for code in ("from pathlib import Path\np=Path('a')\np.write_bytes(b'abc')",
                     "pathlib.Path('a').write_text('new')", "open('a', mode='a').write(text)",
                     "with Path('a').open('w') as f:\n f.write('x')"):
            for cmd in ("python3 - <<'PY'\n" + code + "\nPY\ngit diff",
                        "python -c " + shlex.quote(code)):
                with self.subTest(cmd=cmd):
                    self.assertEqual(self.targets(cmd), ("a",))
                    self.assertEqual(self.targets("/bin/zsh -lc " + shlex.quote(cmd)), ("a",))

    def test_read_commands(self):
        for cmd in ("git status --short", "cat README.md 2>&1", "sed -n '1,4p' a",
                    "rg 'x > y' .", "echo 'cat > file'", "cat <in >/dev/null",
                    "python3 -c \"print(open('a').read())\"", "python3 - <<'PY'\nprint(a > b)\nPY"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.targets(cmd), ())

    def test_directories_moves_and_mixed_targets(self):
        self.assertEqual(self.targets("cd src && mv old new; touch other"), ("src/new", "src/old", "src/other"))
        self.assertEqual(self.targets("cp from to", workdir="/project/docs"), ("docs/to",))
        self.assertEqual(self.targets("cd docs && rm old && echo x > new"), ("docs/new", "docs/old"))

    def test_dynamic_or_escaping_targets_never_become_literal_paths(self):
        for cmd in ("echo a > $out", "rm ../foo", "echo a > /other/a", "touch *.md",
                    "python -c 'Path(destination).write_text(text)'", "cd $dir && tee a",
                    "touch " + " ".join("f%d" % n for n in range(101))):
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                self.targets(cmd)
