"""PR history and API contracts, with no remote traffic."""
from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from contractmesh.cli.main import main
from contractmesh.cli.pr_remote import PullRequests
from contractmesh.engine.pr_history import learn_from_reviews
from contractmesh.engine.pr_report import MARKER, _code
from contractmesh.paths import templates_dir

RULE = "Always retain the original delivery timestamp."
ROW = {"id": 1, "reviewer": "alex", "path": "src/example.py", "line": 3, "body": RULE}
GIT = {"base": "a" * 40, "head": "b" * 40}


def export(number, **changes):
    return {"number": number, "merged": True, "comments": [{**ROW, **changes}]}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(templates_dir() / "basic", self.root, dirs_exist_ok=True)

    def test_recurrence_preserves_evidence_and_is_never_policy(self):
        pulls = [export(7), export(7), export(8, body="- Please " + RULE, id=55)]
        result = learn_from_reviews(self.root, pulls, ["alex"])
        self.assertTrue(result["requires_human_review"])
        self.assertEqual(result["trust_level"], "inferred")
        rule, = result["suggestions"]
        self.assertEqual(rule["pr_count"], 2)
        self.assertEqual([c["number"] for c in rule["evidence"]], [7, 8])
        self.assertEqual(rule["evidence"][1]["comment_id"], 55)
        self.assertEqual(rule["evidence"][1]["line"], 3)
        output = io.StringIO()
        with redirect_stdout(output), patch("sys.stdin", io.StringIO(json.dumps(pulls))):
            code = main(["--workspace", str(self.root), "pr", "learn", "--from-json", "-", "--reviewer", "alex"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue()), result)
        self.assertFalse((self.root / ".contractmesh").exists())

    def test_ignore_unselected_unsafe_and_unconfirmed_evidence(self):
        pulls = [export(1), export(1, id=2), {**export(2), "merged": False}, export(3, bot=True),
                 export(4, reviewer="mallory"), export(5, deleted=True), export(6, reply=True),
                 export(7, path="../src/secret.py"), export(8, path="private/passwords"),
                 export(9, body="> " + RULE), export(10, body="```\n" + RULE + "\n```"),
                 export(11, body="Never retain the original delivery timestamp."), export(12, pending=True)]
        result = learn_from_reviews(self.root, pulls, ["alex"])
        self.assertEqual(result["suggestions"], [])
        self.assertNotIn("secret.py", json.dumps(result))
        self.assertEqual(result["skipped"]["outside_scope"], 2)
        for selected in ([], ["cli[bot]"]):
            with self.assertRaises(ValueError):
                learn_from_reviews(self.root, pulls, selected)

    def test_distinct_thresholds_and_portuguese(self):
        pulls = [export(n, body=f"Não exceder {limit} itens por página.")
                 for n, limit in enumerate([50, 70, 50], 1)]
        result = learn_from_reviews(self.root, pulls, ["alex"])
        self.assertEqual(result["suggestions"][0]["pr_count"], 2)
        self.assertNotIn("70 itens", json.dumps(result))


class RemoteTests(unittest.TestCase):
    def test_native_github_and_bitbucket_create_update_and_skip(self):
        for provider in ("github", "bitbucket"):
            gh = provider == "github"
            client = PullRequests(provider, "team/demo")
            info = ({"state": "open", "base": {"sha": GIT["base"]}, "head": {"sha": GIT["head"]}} if gh
                    else {"state": "OPEN", "destination": {"commit": {"hash": GIT["base"]}},
                          "source": {"commit": {"hash": GIT["head"]}}})
            details = "/pulls/4" if gh else "/pullrequests/4"
            discussion = "/issues/4/comments" if gh else details + "/comments"
            content = MARKER + "new"

            def page(rows):
                return rows if gh else {"values": rows}

            def comment(author, message):
                return ({"id": 8, "user": {"login": author}, "body": message} if gh else
                        {"id": 8, "user": {"uuid": author}, "content": {"raw": message}})

            for rows, expected in (([comment("other", MARKER)], "created"),
                                   ([comment("ci", MARKER)], "updated"),
                                   ([comment("ci", content)], "unchanged")):
                with patch.object(client, "_request", side_effect=[page(rows), info, {}]) as api:
                    self.assertEqual(client.publish(4, "ci", GIT, content), expected)
                    self.assertTrue(api.call_args_list[0].args[1].startswith(discussion + "?"))
                    self.assertEqual(api.call_args_list[1].args, ("GET", details))
                    if expected == "unchanged":
                        self.assertEqual(api.call_count, 2)
                    else:
                        verb, path, payload = api.call_args.args
                        if expected == "created":
                            self.assertEqual((verb, path), ("POST", discussion))
                        else:
                            self.assertEqual((verb, path), ("PATCH", "/issues/comments/8") if gh
                                             else ("PUT", discussion + "/8"))
                        self.assertEqual(payload, {"body": content} if gh else {"content": {"raw": content}})
            with patch.object(client, "_request", side_effect=[page([]), info]) as api:
                with self.assertRaisesRegex(ValueError, "revisions changed"):
                    client.publish(4, "ci", {**GIT, "head": "old"}, content)
                self.assertEqual(api.call_count, 2)
            duplicates = [comment("ci", MARKER), comment("ci", MARKER)]
            with patch.object(client, "_request", return_value=page(duplicates)) as api:
                with self.assertRaisesRegex(ValueError, "Multiple"):
                    client.publish(4, "ci", GIT, content)
                self.assertEqual(api.call_count, 1)

    def test_review_comment_adapters_and_pagination(self):
        github = PullRequests("github", "team/demo")
        row = {"id": 9, "user": {"login": "alex", "type": "User"}, "path": ROW["path"],
               "line": 3, "body": RULE}
        with patch.object(github, "_request", side_effect=[{"merged": True}, [row], {"merged": False}]) as api:
            result = github.history([1, 2])
            self.assertEqual(api.call_args_list[1].args[1], "/pulls/1/comments?per_page=100&page=1")
            self.assertEqual(result[0]["comments"][0]["reviewer"], "alex")
            self.assertFalse(result[1]["merged"])
        bitbucket = PullRequests("bitbucket", "team/demo")
        row = {"id": 9, "user": {"uuid": "{id}", "type": "user"},
               "inline": {"path": ROW["path"], "to": 3}, "content": {"raw": RULE}}
        with patch.object(bitbucket, "_request", side_effect=[
            {"state": "MERGED"}, {"values": [], "next": "https://invalid.example"}, {"values": [row]},
        ]) as api:
            result = bitbucket.history([4])
            self.assertEqual(api.call_args.args[1], "/pullrequests/4/comments?pagelen=100&page=2")
            self.assertEqual(result[0]["comments"][0]["reviewer"], "{id}")
            self.assertEqual(result[0]["comments"][0]["line"], 3)

    def test_invalid_remote_or_redirect_cannot_forward_credentials(self):
        for bad in ("one", "x/y/z", "x/..", "x/y?token", "//bad.example"):
            with self.assertRaises(ValueError):
                PullRequests("github", bad)
        with patch.dict(os.environ, GITHUB_TOKEN="hidden"), patch("http.client.HTTPSConnection") as factory:
            conn = factory.return_value
            conn.getresponse.return_value.status = 302
            with self.assertRaisesRegex(ValueError, "HTTP 302") as exc:
                PullRequests("github", "team/demo").history([3])
            self.assertNotIn("hidden", str(exc.exception))
            self.assertEqual(conn.request.call_count, 1)
            factory.assert_called_once_with("api.github.com", timeout=20)
        self.assertEqual(_code("`\n@team![x]"), "`___team__x_`")
