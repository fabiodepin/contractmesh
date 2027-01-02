"""Optional local counters for a pilot. Never persist hook inputs or excerpts."""
from __future__ import annotations

import json
import re
import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone

from .agent_hooks import _store
from .workspace_paths import workspace_layout

CLIENTS = ("codex", "claude-code", "cursor")
LABELS = ("useful", "unnecessary", "neutral")
EVENTS = ("task", "matched", "unavailable", "pause")
ID = re.compile(r"[a-f0-9]{16}")


def _directory(workspace):
    directory = workspace_layout(workspace).cache_dir / "agent-hooks" / "activity"
    if directory.resolve() != directory:
        raise ValueError("Unsafe activity directory")
    return directory


def record(workspace, client, kind):
    if client not in CLIENTS or kind not in EVENTS:
        raise ValueError("Invalid hook event")
    key = secrets.token_hex(8)
    day = datetime.now(timezone.utc).date().isoformat()
    _store(_directory(workspace) / (key + ".json"), {"day": day, "client": client, "kind": kind})
    return key


def _read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 512:
        raise ValueError("Unsafe activity record")
    item = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(item, dict) or item.get("client") not in CLIENTS
            or item.get("kind") not in EVENTS or item.get("label") not in (None, *LABELS)
            or not isinstance(item.get("day"), str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", item["day"])):
        raise ValueError("Invalid activity record")
    return item


def annotate(workspace, key, label):
    if not ID.fullmatch(key) or label not in LABELS:
        raise ValueError("Expected a pause ID and a supported label")
    path = _directory(workspace) / (key + ".json")
    item = _read(path)
    if item["kind"] != "pause":
        raise ValueError("Only pauses can receive feedback")
    _store(path, {k: item[k] for k in ("day", "client", "kind")} | {"label": label})


def statistics(workspace, days):
    if not 1 <= days <= 365:
        raise ValueError("Choose 1 to 365 days")
    today = datetime.now(timezone.utc).date()
    start = (today - timedelta(days=days - 1)).isoformat()
    counts = Counter()
    pauses = []
    for path in _directory(workspace).glob("*.json"):
        if not ID.fullmatch(path.stem):
            continue
        item = _read(path)
        if not start <= item["day"] <= today.isoformat():
            continue
        counts[item["kind"]] += 1
        if item["kind"] == "pause":
            label = item.get("label", "unrated")
            counts[label] += 1
            pauses.append(dict(id=path.stem, day=item["day"], client=item["client"], label=label))
    return dict(days=days, tasks=counts["task"] + counts["matched"], matched=counts["matched"],
                unavailable=counts["unavailable"], interruptions=counts["pause"],
                feedback={k: counts[k] for k in (*LABELS, "unrated")},
                pauses=sorted(pauses, key=lambda p: (p["day"], p["id"]), reverse=True))
