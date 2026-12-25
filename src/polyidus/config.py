"""Loads polyidus.yaml. It holds secret references, never secret values."""

import os
from pathlib import Path
from typing import Any, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator


def resolve_secret(reference: str) -> str:
    """Reads ``env:NAME`` or ``file:/path``."""
    kind, _, target = reference.partition(":")
    if kind == "env":
        value = os.environ.get(target, "")
    elif kind == "file":
        try:
            value = Path(target).read_text(encoding="utf-8").strip()
        except OSError as e:
            raise ValueError(f"cannot read secret {reference!r}: {e.strerror}") from e
    else:
        # The value is not repeated: it may be a secret pasted in by mistake.
        raise ValueError("a secret must be a reference: 'env:NAME' or 'file:/path'")
    if not value:
        raise ValueError(f"secret {reference!r} is missing or empty")
    return value


class SubmitterConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    token: SecretStr
    systems: frozenset[str] = Field(min_length=1)

    @field_validator("token", mode="before")
    @classmethod
    def _resolve(cls, reference: Any) -> str:
        return resolve_secret(str(reference))


class SystemConfig(BaseModel):
    """Other keys, such as resources, are ignored until they are built."""

    drift_features: tuple[str, ...] = ()  # what every drift run should contain


class Config(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    database: Path = Path("polyidus.db")
    submitters: dict[str, SubmitterConfig] = Field(min_length=1)
    systems: dict[str, SystemConfig] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        tokens: set[str] = set()
        for name, submitter in self.submitters.items():
            if unknown := submitter.systems - self.systems.keys():
                raise ValueError(f"submitter {name!r} names unknown systems: {sorted(unknown)}")
            token = submitter.token.get_secret_value()
            if token in tokens:
                raise ValueError(f"submitter {name!r} shares its token with another submitter")
            tokens.add(token)
        return self


def load_config(path: Path) -> Config:
    return Config.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
