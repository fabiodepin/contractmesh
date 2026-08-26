#!/usr/bin/env python3
"""Errors for the change-bindings engine."""

from __future__ import annotations

from typing import Any


class ChangeBindingsError(Exception):
    """Structured failure for change-binding resolution (no traceback to MCP)."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        path: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.path is not None:
            payload["path"] = self.path
        if self.details:
            payload["details"] = self.details
        return payload
