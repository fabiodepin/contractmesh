"""Which in-scope paths actually received a check, independent of its verdict."""
from __future__ import annotations

from collections.abc import Iterable


class CheckCoverage:
    def __init__(self, paths: Iterable[str]):
        self._paths = {p: {"path": p, "checks": [], "gaps": []} for p in sorted(set(paths))}

    def checked(self, path: str, kind: str) -> None:
        checks = self._paths[path]["checks"]
        if kind not in checks:
            checks.append(kind)

    def skipped(self, path: str, reason: str, **details) -> None:
        self._paths[path]["gaps"].append({"reason": reason, **details})

    def merge(self, report: dict, prefix: str = "") -> None:
        """Only changed paths are in scope, even when validating a whole feature."""
        for row in report["paths"]:
            path = prefix + row["path"]
            if path in self._paths:
                for kind in row["checks"]:
                    self.checked(path, kind)
                # Another check can cover a path with no applicable obligation.
                self._paths[path]["gaps"].extend(
                    gap for gap in row["gaps"] if gap["reason"] != "no_applicable_check"
                )

    def report(self) -> dict:
        rows = [
            row if row["checks"] or row["gaps"] else {**row, "gaps": [{"reason": "no_applicable_check"}]}
            for row in self._paths.values()
        ]
        checked = sum(bool(row["checks"]) for row in rows)
        if not checked:
            status = "not_assessed"
        elif checked < len(rows) or any(row["gaps"] for row in rows):
            status = "partial"
        else:
            status = "assessed"
        return {"status": status, "total_paths": len(rows), "checked_paths": checked, "paths": rows}
