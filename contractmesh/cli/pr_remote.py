"""Explicit CLI-only access to GitHub and Bitbucket Cloud pull requests."""
from __future__ import annotations

import http.client
import json
import os
import re

from contractmesh.engine.pr_report import MARKER


class PullRequests:
    """Use only fixed API origins. Never follow redirects or remote pagination URLs."""

    def __init__(self, provider: str, repository: str):
        if provider not in ("github", "bitbucket") or not repository or not re.fullmatch(
                r"[\w-][\w.-]*/[\w.-]+", repository, re.ASCII) or repository.split("/")[1] in (".", ".."):
            raise ValueError("Expected github or bitbucket and --repository OWNER/REPO.")
        self.github = provider == "github"
        self.host = "api.github.com" if self.github else "api.bitbucket.org"
        self.root = ("/repos/" if self.github else "/2.0/repositories/") + repository
        self.provider = provider
        self.repository = repository

    def _request(self, method: str, path: str, body: dict | None = None):
        variable = "GITHUB_TOKEN" if self.github else "BITBUCKET_TOKEN"
        token = os.environ.get(variable)
        if not token or not token.isprintable():
            raise ValueError(f"Set {variable} for explicit remote operations.")
        headers = {"Authorization": f"Bearer {token}", "User-Agent": "ContractMesh",
                   "Accept": "application/json", "Content-Type": "application/json"}
        connection = http.client.HTTPSConnection(self.host, timeout=20)
        try:
            connection.request(method, self.root + path, json.dumps(body) if body else None, headers)
            response = connection.getresponse()
            if not 200 <= response.status < 300:
                raise ValueError(f"{self.provider} {method} failed (HTTP {response.status}).")
            content = response.read(8_000_001)
            if len(content) > 8_000_000:
                raise ValueError("PR response too large.")
            return json.loads(content)
        except (OSError, http.client.HTTPException, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Cannot read {self.provider} response.") from exc
        finally:
            connection.close()

    def _path(self, number: int):
        if type(number) is not int or number <= 0:
            raise ValueError("Specify a positive PR number.")
        return f"/pulls/{number}" if self.github else f"/pullrequests/{number}"

    def _comments(self, path: str):
        for page in range(1, 11):
            size = "per_page" if self.github else "pagelen"
            batch = self._request("GET", f"{path}/comments?{size}=100&page={page}")
            rows = batch if self.github else batch["values"]
            if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
                raise ValueError("Unexpected comment response.")
            yield from rows
            more = len(rows) == 100 if self.github else bool(batch.get("next"))
            if not more:
                return
        raise ValueError("Comment page limit reached. Use a narrower offline export.")

    def _author(self, comment):
        return (comment.get("user") or {}).get("login" if self.github else "uuid")

    def _body(self, comment):
        return comment.get("body") if self.github else (comment.get("content") or {}).get("raw")

    def history(self, numbers: list[int]):
        if not numbers or len(numbers) > 50:
            raise ValueError("Select 1 to 50 PRs with --number.")
        pulls = []
        for number in sorted(set(numbers)):
            path = self._path(number)
            pr = self._request("GET", path)
            merged = pr["merged"] is True if self.github else pr["state"] == "MERGED"
            comments = []
            pulls.append({"number": number, "merged": merged, "comments": comments})
            if not merged:
                continue
            for item in self._comments(path):
                location = item if self.github else item.get("inline") or {}
                if not location.get("path"):
                    continue
                user = item.get("user") or {}
                comments.append({
                    "id": item["id"], "reviewer": self._author(item), "body": self._body(item),
                    "bot": user.get("type") != ("User" if self.github else "user"),
                    "path": location["path"],
                    "line": (location.get("line") or location.get("original_line") if self.github
                             else location.get("to") or location.get("from")),
                    "reply": bool(item.get("in_reply_to_id") or item.get("parent")),
                    "deleted": item.get("deleted"), "pending": item.get("pending"),
                })
        return pulls

    def publish(self, number: int, author: str, revisions: dict, markdown: str) -> str:
        if not author or not author.strip():
            raise ValueError("Specify --author with the posting login or Bitbucket UUID.")
        path = self._path(number)
        discussion = f"/issues/{number}" if self.github else path
        matches = [item for item in self._comments(discussion)
                   if self._author(item) == author and not item.get("deleted") and not item.get("inline")
                   and not item.get("parent") and not item.get("pending")
                   and (self._body(item) or "").replace("\r\n", "\n").startswith(MARKER)]
        if len(matches) > 1:
            raise ValueError("Multiple matching report comments. Resolve duplicates before publishing.")
        pr = self._request("GET", path)
        if self.github:
            base, head = pr["base"]["sha"], pr["head"]["sha"]
        else:
            base, head = pr["destination"]["commit"]["hash"], pr["source"]["commit"]["hash"]
        if pr["state"].lower() != "open" or base != revisions["base"] or head != revisions["head"]:
            raise ValueError("PR closed or revisions changed. Fetch the exact destination and source tips.")
        payload = {"body": markdown} if self.github else {"content": {"raw": markdown}}
        if not matches:
            self._request("POST", discussion + "/comments", payload)
            return "created"
        if self._body(matches[0]).replace("\r\n", "\n").rstrip() == markdown.rstrip():
            return "unchanged"
        identifier = matches[0]["id"]
        if type(identifier) is not int or identifier < 1:
            raise ValueError("Invalid report comment ID.")
        if self.github:
            self._request("PATCH", f"/issues/comments/{identifier}", payload)
        else:
            self._request("PUT", f"{path}/comments/{identifier}", payload)
        return "updated"
