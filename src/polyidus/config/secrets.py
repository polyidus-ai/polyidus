"""References to secrets. A config never contains the secret itself."""

import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath


class SecretError(ValueError):
    """The secret cannot be read. The message names the reference, never the value."""


@dataclass(frozen=True)
class SecretRef:
    """``env:NAME`` or ``file:/path``. Nothing is read until ``read`` is called."""

    reference: str

    def __post_init__(self) -> None:
        # The value is not repeated: it may be a secret pasted in by mistake.
        kind, _, target = self.reference.partition(":")
        if kind == "env" and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", target):
            return
        if kind == "file":
            if PurePosixPath(target).is_absolute() or PureWindowsPath(target).is_absolute():
                return
            raise ValueError("The file of a secret must be a full path.")
        raise ValueError("A secret must be a reference, not the secret itself.")

    def read(self) -> str:
        kind, _, target = self.reference.partition(":")
        if kind == "env":
            value = os.environ.get(target, "")
        else:
            try:
                value = Path(target).read_text(encoding="utf-8").strip()
            except (OSError, UnicodeDecodeError) as e:
                raise SecretError(f"cannot read secret {self.reference!r}") from e
        if not value:
            raise SecretError(f"secret {self.reference!r} is missing or empty")
        return value
