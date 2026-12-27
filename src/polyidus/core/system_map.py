"""The target system as a graph. It exists only if the config had no errors.

It does not know where the information came from, so nothing here mentions YAML.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from types import MappingProxyType
from typing import Any


def _read_only() -> Mapping[Any, Any]:
    return MappingProxyType({})


@dataclass(frozen=True)
class ColumnRef:
    dataset: str
    column: str | None  # None: any column, because nothing says which

    def __str__(self) -> str:
        return f"{self.dataset}.{self.column}" if self.column else self.dataset


@dataclass(frozen=True)
class Location:
    """Where to look for evidence, or where to send a report."""

    connection: str
    fields: Mapping[str, Any]  # depends on the tool, such as {"table": "clean.transactions"}


@dataclass(frozen=True)
class Dataset:
    name: str
    external: bool = False
    data: Location | None = None
    changes: tuple[Location, ...] = ()
    owner: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class Process:
    name: str
    reads: tuple[str, ...] = ()
    writes: tuple[str, ...] = ()
    covers: Mapping[str, timedelta] = field(default_factory=_read_only)
    derives: Mapping[ColumnRef, tuple[ColumnRef, ...]] = field(default_factory=_read_only)
    runs: tuple[Location, ...] = ()
    changes: tuple[Location, ...] = ()
    logs: tuple[Location, ...] = ()
    owner: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class System:
    name: str
    features: Mapping[str, ColumnRef]  # by the name that the drift tool reports
    notify: tuple[Location, ...] = ()


@dataclass(frozen=True)
class SystemMap:
    datasets: Mapping[str, Dataset]
    processes: Mapping[str, Process]
    systems: Mapping[str, System]

    def start(self, system: str, feature: str) -> ColumnRef | None:
        """Where tracing starts. None if the drift tool's feature is not in the config."""
        return self.systems[system].features.get(feature)

    def expected_features(self, system: str) -> tuple[str, ...]:
        """What every drift run for ``system`` should contain."""
        return tuple(self.systems[system].features)

    def writers(self, dataset: str) -> tuple[Process, ...]:
        return tuple(p for p in self.processes.values() if dataset in p.writes)
