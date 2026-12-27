"""What is known about each tool. Supporting a new one in the format is one entry in TOOLS.

A location class is a type from the spec, such as table. All tools of that type share it.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, ClassVar, Literal

from pydantic import AfterValidator, Field

from .models import Connection, StrictModel, fail


class Purpose(StrEnum):
    DATA = "data"
    RUNS = "runs"
    CHANGES = "changes"
    LOGS = "logs"
    NOTIFY = "notify"


# --- Matching "allow" entries. Only "*" is special. ---


def _positions(pattern: str, text: str) -> set[int]:
    """Where in ``pattern`` we can be after reading all of ``text``."""

    def skip_stars(positions: Iterable[int]) -> set[int]:
        result = set()
        for p in positions:
            result.add(p)
            while p < len(pattern) and pattern[p] == "*":
                p += 1
                result.add(p)
        return result

    current = skip_stars({0})
    for char in text:
        current = skip_stars(
            p if pattern[p] == "*" else p + 1
            for p in current
            if p < len(pattern) and pattern[p] in ("*", char)
        )
    return current


def matches(pattern: str, text: str) -> bool:
    return len(pattern) in _positions(pattern, text)


def matches_start(pattern: str, start: str) -> bool:
    """Whether ``pattern`` matches any text that begins with ``start``."""
    return bool(_positions(pattern, start))


# --- Location types ---


def _no_star(value: str) -> str:
    if "*" in value:
        fail('"*" can be used only in "allow".', "Name one place exactly.")
    return value


def _no_parent(value: str) -> str:
    if ".." in value.replace("\\", "/").split("/"):
        fail('A path must not contain "..".')
    return value


Exact = Annotated[str, Field(min_length=1), AfterValidator(_no_star)]
FilePath = Annotated[Exact, AfterValidator(_no_parent)]


class LocationType(StrictModel):
    """The fields beside ``connection``."""

    main: ClassVar[str]  # the field that "allow" is compared with
    allow_field: ClassVar[str] = "allow"

    def allowed_by(self, connection: Connection) -> bool:
        value = getattr(self, self.main)
        return any(isinstance(e, str) and matches(e, value) for e in self._entries(connection))

    def _entries(self, connection: Connection) -> list[Any]:
        return getattr(connection, self.allow_field) or []


class AnyTable(LocationType):
    """A table is allowed if at least one of its columns is."""

    main: ClassVar[str] = "table"
    table: Exact

    def allowed_by(self, connection: Connection) -> bool:
        return any(matches_start(e, f"{self.table}.") for e in self._columns(connection))

    def allows_column(self, connection: Connection, column: str) -> bool:
        return any(matches(e, f"{self.table}.{column}") for e in self._columns(connection))

    def _columns(self, connection: Connection) -> list[str]:
        # A bare table name is reported where it is written. Reading it as "all columns"
        # here avoids reporting the same mistake again at every box.
        entries = [e for e in self._entries(connection) if isinstance(e, str)]
        return [f"{e}.*" if names_bare_table(e) else e for e in entries]


def names_bare_table(entry: str) -> bool:
    return "*" not in entry and entry.count(".") < 2


class TableLocation(AnyTable):
    time_column: Exact | None = None


class RunHistoryLocation(AnyTable):
    needs: ClassVar[tuple[str, ...]] = ("job", "started_at", "ended_at", "status")
    job: Exact


class ChangeHistoryLocation(AnyTable):
    needs: ClassVar[tuple[str, ...]] = ("subject", "changed_at", "summary")
    subject: Exact


class FilesLocation(LocationType):
    main: ClassVar[str] = "path"
    path: FilePath
    format: Literal["parquet", "csv", "json"]
    time_column: Exact | None = None


class StreamLocation(LocationType):
    main: ClassVar[str] = "topic"
    topic: Exact


class KeyValueLocation(LocationType):
    main: ClassVar[str] = "namespace"
    namespace: Exact


class JobLocation(LocationType):
    main: ClassVar[str] = "job"
    job: Exact
    task: Exact | None = None


class JobLogsLocation(JobLocation):
    allow_field: ClassVar[str] = "allow_logs"


class RepositoryLocation(LocationType):
    main: ClassVar[str] = "repo"
    repo: Exact
    path: FilePath | None = None
    environment: Exact | None = None


class LogStoreLocation(LocationType):
    main: ClassVar[str] = "labels"
    labels: Annotated[dict[str, Exact], Field(min_length=1)]

    def allowed_by(self, connection: Connection) -> bool:
        return any(
            isinstance(e, dict) and e.items() <= self.labels.items()
            for e in self._entries(connection)
        )


class SlackDestination(LocationType):
    main: ClassVar[str] = "channel"
    channel: Exact


class EmailDestination(LocationType):
    main: ClassVar[str] = "to"
    to: Exact


# --- Tools ---


@dataclass(frozen=True)
class Tool:
    kind: str  # as in "a table tool"
    locations: Mapping[Purpose, type[LocationType]]
    auth: frozenset[str]
    address: frozenset[str] = frozenset()
    connector_built: bool = False
    auth_built: frozenset[str] = frozenset()

    def has(self, location: type[LocationType]) -> bool:
        return any(issubclass(t, location) for t in self.locations.values())


TOOLS: dict[str, Tool] = {
    "postgres": Tool(
        kind="table",
        locations={
            Purpose.DATA: TableLocation,
            Purpose.RUNS: RunHistoryLocation,
            Purpose.CHANGES: ChangeHistoryLocation,
        },
        auth=frozenset({"password"}),
        address=frozenset({"host", "database"}),
    ),
    "s3": Tool(
        kind="files",
        locations={Purpose.DATA: FilesLocation},
        auth=frozenset({"password", "workload_identity"}),
        address=frozenset({"bucket"}),
    ),
    "kafka": Tool(
        kind="stream",
        locations={Purpose.DATA: StreamLocation},
        auth=frozenset({"password"}),
        address=frozenset({"host"}),
    ),
    "redis": Tool(
        kind="key-value",
        locations={Purpose.DATA: KeyValueLocation},
        auth=frozenset({"password"}),
        address=frozenset({"host"}),
    ),
    "airflow": Tool(
        kind="job runner",
        locations={Purpose.RUNS: JobLocation, Purpose.LOGS: JobLogsLocation},
        auth=frozenset({"password", "token"}),
        address=frozenset({"url"}),
    ),
    "github": Tool(
        kind="code repository",
        locations={Purpose.CHANGES: RepositoryLocation},
        auth=frozenset({"token", "github_app"}),
    ),
    "loki": Tool(
        kind="log store",
        locations={Purpose.LOGS: LogStoreLocation},
        auth=frozenset({"password", "token"}),
        address=frozenset({"url"}),
    ),
    "slack": Tool(
        kind="message",
        locations={Purpose.NOTIFY: SlackDestination},
        auth=frozenset({"token"}),
    ),
    "email": Tool(
        kind="message",
        locations={Purpose.NOTIFY: EmailDestination},
        auth=frozenset({"password"}),
        address=frozenset({"host", "sender"}),
    ),
}
