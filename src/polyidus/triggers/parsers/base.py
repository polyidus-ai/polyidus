"""The interface every drift-tool parser follows."""

from collections.abc import Sequence
from typing import Any, Protocol

from pydantic import ValidationError

from polyidus.core.drift import FeatureDrift


class ParseError(Exception):
    """The tool's result cannot be used. ``path`` locates the problem in the request."""

    def __init__(self, path: str, message: str):
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message

    @classmethod
    def from_validation(cls, error: ValidationError, prefix: str) -> "ParseError":
        first = error.errors()[0]
        return cls(format_path((prefix, *first["loc"])), first["msg"])


class DriftParser(Protocol):
    def parse(self, result: dict[str, Any], tool_version: str | None) -> list[FeatureDrift]: ...


def format_path(parts: Sequence[int | str]) -> str:
    """("result", "metrics", 1, "id") -> "result.metrics[1].id"."""
    path = ""
    for part in parts:
        path += f"[{part}]" if isinstance(part, int) else f".{part}"
    return path.lstrip(".")
