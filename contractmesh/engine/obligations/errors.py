#!/usr/bin/env python3
"""Structured errors for completion_check (no tracebacks to agents)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CompletionCheckError(Exception):
    """Raised when completion_check inputs or workspace preconditions are invalid."""

    code: str
    message: str
    path: str | None = None
    details: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
        }
        if self.path is not None:
            body["path"] = self.path
        return {"error": body}

    def __str__(self) -> str:
        return self.message
