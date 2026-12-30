"""Versioned, human-declared decisions. No network or writes on the MCP path."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .index_policy import load_index_policy
from .intent import checked_file, load_decision, read_bytes
from .workspace_manifest import load_workspace_manifest

_HASH = re.compile(r"sha256:[0-9a-f]{64}")
_FIELDS = {"contract_id", "version", "approved_by", "approved_on", "reason", "references", "adrs"}


def _text(value, field):
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value) > 500:
        raise ValueError(f"Expected nonempty, single-line {field} (up to 500 characters)")
    return value.strip()


def reference(url):
    """Canonical web references only. Never follow a URL from a workspace."""
    parsed = urlsplit(_text(url, "reference"))
    if (parsed.scheme != "https" or not parsed.hostname or parsed.netloc != parsed.hostname
            or parsed.query or parsed.fragment or not re.fullmatch(r"[a-z0-9.-]+", parsed.hostname)
            or not re.fullmatch(r"/[\w./-]+", parsed.path) or ".." in parsed.path.split("/")):
        raise ValueError("Use an HTTPS decision link without credentials, query or fragment")
    provider, key = "external", parsed.path
    if parsed.hostname == "github.com" and re.fullmatch(r"/[\w.-]+/[\w.-]+/(issues|pull)/[1-9]\d*", parsed.path):
        provider, key = "github", parsed.path.rsplit("/", 1)[1]
    elif parsed.hostname == "bitbucket.org" and re.fullmatch(r"/[\w.-]+/[\w.-]+/pull-requests/[1-9]\d*", parsed.path):
        provider, key = "bitbucket", parsed.path.rsplit("/", 1)[1]
    elif re.fullmatch(r"/browse/[A-Z][A-Z0-9_]+-[1-9]\d*", parsed.path):
        provider, key = "jira", parsed.path.split("/")[-1]
    return {"provider": provider, "key": key, "url": url}


def import_reference(payload):
    """Reduce one saved provider response to a ticket link, never an approval."""
    if not isinstance(payload, dict):
        raise ValueError("Expected an issue or PR object")
    if "html_url" in payload:
        provider, url, key = "github", payload["html_url"], payload.get("number")
    elif "links" in payload:
        provider, url, key = "bitbucket", payload["links"]["html"]["href"], payload.get("id")
    else:
        provider, key = "jira", payload.get("key")
        url = str(payload.get("self", "")).split("/rest/api/")[0] + f"/browse/{key}"
    ref = reference(url)
    if ref["provider"] != provider or ref["key"] != str(key):
        raise ValueError("Provider ID does not match its web link")
    return url


def _validate(row, cid):
    if not isinstance(row, dict) or set(row) != _FIELDS or row["contract_id"] != cid:
        raise ValueError(f"Invalid decision record for {cid}")
    for key in ("version", "approved_by", "approved_on", "reason"):
        _text(row[key], key)
    if date.fromisoformat(row["approved_on"]).isoformat() != row["approved_on"]:
        raise ValueError("Use YYYY-MM-DD")
    if not _HASH.fullmatch(row["version"]) or not isinstance(row["adrs"], dict):
        raise ValueError("Invalid decision version or ADRs")
    for key, value in row["adrs"].items():
        if not _HASH.fullmatch(_text(value, key)):
            raise ValueError("Invalid ADR digest")
    if not isinstance(row["references"], list) or not (row["references"] or row["adrs"]):
        raise ValueError("Provide an accepted ADR, a ticket or a decision link")
    for url in row["references"]:
        reference(url)


def _log(policy, doc):
    return checked_file(policy, Path(doc["path"]).with_suffix(".decisions.jsonl").as_posix())


def _adr_versions(adrs, local):
    return {a["external_id"]: local[a["id"]]["content_hash"] for a in adrs if a.get("external_id")}


def decision_history(policy, doc, version, adrs, local):
    name = Path(doc["path"]).with_suffix(".decisions.jsonl").as_posix()
    if not policy.allows(name, count=False):
        return {"status": "excluded"}
    path = _log(policy, doc)
    if not path.exists():
        return {"status": "unrecorded"}
    versions = _adr_versions(adrs, local)
    records = []
    for line in read_bytes(path).decode().splitlines():
        row = json.loads(line)
        _validate(row, doc["external_id"])
        current = row["version"] == version and all(versions.get(k) == v for k, v in row["adrs"].items())
        records.append({**row, "current": current, "references": [reference(u) for u in row["references"]]})
    return {"status": "declared" if any(r["current"] for r in records) else "stale",
            "identity_verified": False, "path": name, "records": records}


def record_decision(workspace, manifest, local, *, cid, approver, approved_on, reason,
                    references, adr_ids, write=False):
    config = load_workspace_manifest(workspace)
    if cid not in config["preflight"].get("intent_contracts", []):
        raise ValueError("Select a configured intent contract")
    policy = load_index_policy(workspace, config)
    doc, _, _, _, version, adrs = load_decision(policy, manifest, local, cid)
    versions = _adr_versions(adrs, local)
    if set(adr_ids) - versions.keys():
        raise ValueError("An ADR must be accepted and linked to this contract")
    row = dict(contract_id=cid, version=version, approved_by=approver, approved_on=approved_on,
               reason=reason, references=sorted(set(references)), adrs={k: versions[k] for k in adr_ids})
    _validate(row, cid)
    path = _log(policy, doc)
    decision_history(policy, doc, version, adrs, local)
    line = json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
    if write:
        if path.exists():
            content = read_bytes(path)
            if content and not content.endswith(b"\n"):
                raise ValueError("Decision log must end with a newline")
            if line.encode() in content.splitlines(keepends=True):
                raise ValueError("Decision already recorded")
            if len(content) + len(line.encode()) > 1_000_000:
                raise ValueError("Decision log too large")
        with path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(line)
    return {"record": row, "written": write, "identity_verified": False,
            "path": path.relative_to(workspace.resolve()).as_posix()}
