"""Reads the settings file: where the database is, and who may send drift runs.

It describes Polyidus, not the pipelines it investigates. It holds references to secrets,
never the secrets themselves.
"""

import os
import re
from collections.abc import Hashable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, PlainValidator, ValidationError


class SettingsError(ValueError):
    """The settings cannot be used. The message never repeats a value from the file."""


class SecretError(SettingsError):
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
            raise ValueError("the file of a secret must be a full path")
        raise ValueError("a secret must be a reference, such as env:NAME or file:/full/path")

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


def _secret(value: Any) -> SecretRef:
    return SecretRef(value if isinstance(value, str) else "")


Text = Annotated[str, Field(min_length=1)]


class SubmitterSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    token: Annotated[SecretRef, PlainValidator(_secret)]
    systems: Annotated[list[Text], Field(min_length=1)]  # may send drift runs only for these


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    database: Path = Path("polyidus.db")  # relative to the settings file
    submitters: Annotated[dict[Text, SubmitterSettings], Field(min_length=1)]


def load_settings(path: Path) -> Settings:
    """Raises SettingsError, naming each wrong field."""
    try:
        data = yaml.load(path.read_text(encoding="utf-8-sig"), _Loader)
    except OSError as e:
        raise SettingsError(f"cannot open {path}: {e.strerror}") from e
    except UnicodeDecodeError as e:
        raise SettingsError(f"{path} is not UTF-8 text") from e
    except _Repeated as e:
        raise SettingsError(f"{path}:{e.line}: {e.key!r} is written twice") from None
    except (yaml.YAMLError, ValueError, RecursionError) as e:
        # The library's own message can quote the file, so only the line is used.
        mark = getattr(e, "problem_mark", None)
        line = f":{mark.line + 1}" if mark else ""
        raise SettingsError(f"{path}{line}: this is not valid YAML") from None

    try:
        settings = Settings.model_validate(data)
    except ValidationError as e:
        problems = [
            f"  {'.'.join(str(part) for part in error['loc']) or 'file'}: {error['msg']}"
            for error in e.errors(include_input=False, include_url=False)
        ]
        raise SettingsError("\n".join([f"{path} has mistakes:", *problems])) from None
    return settings.model_copy(update={"database": path.absolute().parent / settings.database})


class _Repeated(Exception):
    def __init__(self, line: int, key: Hashable):
        self.line, self.key = line, key


class _Loader(yaml.SafeLoader):
    """PyYAML silently keeps the last of two repeated keys, which could hide a mistake."""

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Hashable, Any]:
        seen: set[Hashable] = set()
        for key_node, _ in node.value:
            if isinstance(key_node, yaml.ScalarNode):
                if key_node.value in seen:
                    raise _Repeated(key_node.start_mark.line + 1, key_node.value)
                seen.add(key_node.value)
        return super().construct_mapping(node, deep)
