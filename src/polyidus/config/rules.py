"""Step 4: checks that need more than one file. Each rule is one function in RULES.

A rule skips whatever it cannot look up, because another rule already reports that. One
mistake then gives one problem.
"""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import cached_property

from .models import (
    ADDRESS_FIELDS,
    Connection,
    ConnectionsFile,
    DatasetModel,
    LocationModel,
    MainFile,
    PipelineFile,
    ProcessModel,
    SystemFile,
    SystemModel,
    check,
)
from .problems import Problem, Severity, did_you_mean
from .tools import (
    TOOLS,
    AnyTable,
    ChangeHistoryLocation,
    JobLogsLocation,
    LocationType,
    LogStoreLocation,
    Purpose,
    RunHistoryLocation,
    TableLocation,
    Tool,
    names_bare_table,
)
from .yaml_reader import DataPath, Document

WARNING = Severity.WARNING


@dataclass(frozen=True)
class Entry[M]:
    """One named box, system, or connection, and where it is written."""

    name: str
    model: M
    document: Document
    path: DataPath

    def problem(
        self,
        message: str,
        hint: str | None = None,
        at: DataPath = (),
        severity: Severity = Severity.ERROR,
    ) -> Problem:
        return self.document.problem((*self.path, *at), message, hint, severity)


@dataclass(frozen=True)
class LocationUse:
    """A location, which box it belongs to, and what it is for."""

    owner: Entry[DatasetModel] | Entry[ProcessModel] | Entry[SystemModel]
    purpose: Purpose
    at: DataPath  # inside the owner
    model: LocationModel

    def problem(self, message: str, hint: str | None = None, field: str | None = None) -> Problem:
        return self.owner.problem(message, hint, (*self.at, field) if field else self.at)


type AnyFile = PipelineFile | SystemFile | ConnectionsFile


class Draft:
    """All the files together, before anything is known to agree."""

    def __init__(
        self, main: MainFile, main_document: Document, files: list[tuple[AnyFile, Document]]
    ):
        self.main = main
        self.main_document = main_document
        self.all_datasets = _entries(files, PipelineFile, "datasets")
        self.all_processes = _entries(files, PipelineFile, "processes")
        self.all_systems = _entries(files, SystemFile, "systems")
        self.all_connections = _entries(files, ConnectionsFile, "connections")
        # By name. If a name is defined twice, the first is used; a rule reports the second.
        self.datasets: dict[str, Entry[DatasetModel]] = _by_name(self.all_datasets)
        self.processes: dict[str, Entry[ProcessModel]] = _by_name(self.all_processes)
        self.systems: dict[str, Entry[SystemModel]] = _by_name(self.all_systems)
        self.connections: dict[str, Entry[Connection]] = _by_name(self.all_connections)

    @cached_property
    def uses(self) -> list[LocationUse]:
        found = []
        for d in self.datasets.values():
            if d.model.data:
                found.append(LocationUse(d, Purpose.DATA, ("data",), d.model.data))
            found += _uses(d, Purpose.CHANGES, d.model.changes)
        for p in self.processes.values():
            found += _uses(p, Purpose.RUNS, p.model.runs)
            found += _uses(p, Purpose.CHANGES, p.model.changes)
            found += _uses(p, Purpose.LOGS, p.model.logs)
        for s in self.systems.values():
            found += _uses(s, Purpose.NOTIFY, s.model.notify)
        return found

    def tool(self, connection: str) -> Tool | None:
        entry = self.connections.get(connection)
        return TOOLS.get(entry.model.tool) if entry else None

    @cached_property
    def usable(self) -> list[tuple[LocationUse, LocationType, Entry[Connection]]]:
        """Locations whose connection and fields are right."""
        return [
            (use, location, self.connections[use.model.connection])
            for use in self.uses
            if (location := _typed(self, use)[0])
        ]

    @cached_property
    def tables(self) -> dict[str, tuple[TableLocation, Entry[Connection]]]:
        """Datasets that are tables, and may be read at all."""
        return {
            use.owner.name: (location, connection)
            for use, location, connection in self.usable
            if isinstance(location, TableLocation) and location.allowed_by(connection.model)
        }


def _entries(files: list[tuple[AnyFile, Document]], kind: type, section: str) -> list[Entry]:
    return [
        Entry(name, model, document, (section, name))
        for file, document in files
        if isinstance(file, kind)
        for name, model in getattr(file, section).items()
    ]


def _by_name(entries: list[Entry]) -> dict[str, Entry]:
    result: dict[str, Entry] = {}
    for e in entries:
        result.setdefault(e.name, e)
    return result


def _uses(owner: Entry, purpose: Purpose, models: list[LocationModel] | None) -> list[LocationUse]:
    return [LocationUse(owner, purpose, (purpose.value, i), m) for i, m in enumerate(models or ())]


def _typed(draft: Draft, use: LocationUse) -> tuple[LocationType | None, list[Problem]]:
    """The location with the fields of its tool, or what is wrong with them."""
    tool = draft.tool(use.model.connection)
    if tool is None:
        return None, []
    name = draft.connections[use.model.connection].model.tool
    fields = tool.locations.get(use.purpose)
    if fields is None:
        others = [n for n, t in TOOLS.items() if use.purpose in t.locations]
        return None, [
            use.problem(
                f'"{name}" cannot be used for "{use.purpose}".',
                f"Use a connection to one of: {', '.join(others)}.",
            )
        ]
    given = use.model.fields
    needed = [n for n, f in fields.model_fields.items() if f.is_required() and n not in given]
    unknown = [n for n in given if n not in fields.model_fields]
    if unknown:
        hint = f'Use "{needed[0]}".' if needed else did_you_mean(unknown[0], fields.model_fields)
        scope = "" if use.purpose is Purpose.DATA else f' for "{use.purpose}"'
        return None, [
            use.problem(
                f'"{name}" is a {tool.kind} tool and has no field "{unknown[0]}"{scope}.',
                hint or f"Its fields are: {', '.join(fields.model_fields)}.",
                unknown[0],
            )
        ]
    if needed:
        return None, [use.problem(f'Missing "{needed[0]}".', field=needed[0])]
    return check(fields, given, use.owner.document, (*use.owner.path, *use.at))


# --- Names ---


def names_are_unique(draft: Draft) -> Iterator[Problem]:
    groups = (
        [*draft.all_datasets, *draft.all_processes],
        draft.all_systems,
        draft.all_connections,
    )
    for group in groups:
        first: dict[str, Entry] = {}
        for entry in sorted(group, key=lambda e: (e.document.name, e.document.line(e.path))):
            if original := first.get(entry.name):
                place = f"{original.document.name}:{original.document.line(original.path)}"
                yield entry.problem(
                    f'"{entry.name}" is already defined.', f"The first one is at {place}."
                )
            else:
                first[entry.name] = entry


def names_exist(draft: Draft) -> Iterator[Problem]:
    for p in draft.processes.values():
        for field, names in (("reads", p.model.reads), ("writes", p.model.writes)):
            for i, name in enumerate(names or ()):
                if name not in draft.datasets:
                    yield _unknown_dataset(draft, p, name, (field, i))
    for s in draft.systems.values():
        for i, group in enumerate(s.model.features):
            if group.from_ not in draft.datasets:
                yield _unknown_dataset(draft, s, group.from_, ("features", i, "from"))
    for use in draft.uses:
        name = use.model.connection
        if name not in draft.connections:
            yield use.problem(
                f'Unknown connection "{name}".', did_you_mean(name, draft.connections), "connection"
            )
    for submitter, model in draft.main.submitters.items():
        for i, name in enumerate(model.systems):
            if name not in draft.systems:
                yield draft.main_document.problem(
                    ("submitters", submitter, "systems", i),
                    f'Unknown system "{name}".',
                    did_you_mean(name, draft.systems),
                )


def _unknown_dataset(draft: Draft, entry: Entry, name: str, at: DataPath) -> Problem:
    if name in draft.processes:
        return entry.problem(f'"{name}" is a process, not a dataset.', at=at)
    return entry.problem(f'Unknown dataset "{name}".', did_you_mean(name, draft.datasets), at)


# --- Arrows ---


def external_datasets_have_no_writer(draft: Draft) -> Iterator[Problem]:
    for p in draft.processes.values():
        for i, name in enumerate(p.model.writes or ()):
            if (dataset := draft.datasets.get(name)) and dataset.model.external:
                yield p.problem(
                    f'"{name}" is external, so no process may write to it.',
                    'Remove "external: true" if this process creates it.',
                    ("writes", i),
                )


def precision_matches_arrows(draft: Draft) -> Iterator[Problem]:
    """``covers`` and ``derives`` may use only what the process reads and writes."""
    for p in draft.processes.values():
        reads, writes = p.model.reads or [], p.model.writes or []
        if any(name not in draft.datasets for name in (*reads, *writes)):
            continue  # one typo in "reads" would make every matching entry look wrong
        for name in p.model.covers:
            if name not in reads:
                yield p.problem(
                    f'"{name}" is not in "reads".', did_you_mean(name, reads), ("covers", name)
                )
        for output, inputs in p.model.derives.items():
            if (name := _dataset(output)) not in writes:
                yield p.problem(
                    f'"{name}" is not in "writes".', did_you_mean(name, writes), ("derives", output)
                )
            for i, column in enumerate(inputs):
                if (name := _dataset(column)) not in reads:
                    yield p.problem(
                        f'"{name}" is not in "reads".',
                        did_you_mean(name, reads),
                        ("derives", output, i),
                    )


def _dataset(column: str) -> str:
    return column.partition(".")[0]


# --- Tools ---


def connections_fit_their_tool(draft: Draft) -> Iterator[Problem]:
    for c in draft.connections.values():
        name = c.model.tool
        tool = TOOLS.get(name)
        if tool is None:
            hint = did_you_mean(name, TOOLS) or f"Known tools: {', '.join(TOOLS)}."
            yield c.problem(f'Unknown tool "{name}".', hint, ("tool",))
            continue
        for field in ADDRESS_FIELDS:
            given = getattr(c.model, field) is not None
            if field in tool.address and not given:
                yield c.problem(f'"{name}" needs "{field}".', at=(field,))
            elif given and field not in tool.address:
                yield c.problem(f'"{name}" has no field "{field}".', "Remove it.", (field,))
        if c.model.auth.method not in tool.auth:
            yield c.problem(
                f'"{name}" does not support method "{c.model.auth.method}".',
                f"Use {' or '.join(sorted(tool.auth))}.",
                ("auth", "method"),
            )
        if c.model.allow_logs and not tool.has(JobLogsLocation):
            yield c.problem(
                '"allow_logs" is only for job runners.', 'Use "allow".', ("allow_logs",)
            )
        yield from _allow_entries(c, tool)


def _allow_entries(c: Entry[Connection], tool: Tool) -> Iterator[Problem]:
    wants_labels = tool.has(LogStoreLocation)
    for i, entry in enumerate(c.model.allow or ()):
        if isinstance(entry, dict) != wants_labels:
            what = "labels, such as { app: payments }" if wants_labels else "text"
            yield c.problem(f'Entries for "{c.model.tool}" must be {what}.', at=("allow", i))
        elif tool.has(AnyTable) and names_bare_table(entry):
            yield c.problem(
                f'"{entry}" does not say which columns may be read.',
                f'Name them, such as {entry}.id, or allow all with "{entry}.*".',
                ("allow", i),
            )


def locations_fit_their_tool(draft: Draft) -> Iterator[Problem]:
    for use in draft.uses:
        yield from _typed(draft, use)[1]


# --- Access ---


def locations_are_allowed(draft: Draft) -> Iterator[Problem]:
    for use, location, connection in draft.usable:
        model = connection.model
        owner = f"Ask the owner of {connection.document.name} to add it."
        if not location.allowed_by(model):
            value = getattr(location, location.main)
            shown = f'{location.main} "{value}"' if isinstance(value, str) else "these labels"
            yield use.problem(
                f'"{use.model.connection}" does not allow {shown} in "{location.allow_field}".',
                owner,
                location.main,
            )
        elif missing := _missing_history_columns(location, model):
            yield use.problem(
                f'"{use.model.connection}" does not allow these columns of '
                f'"{getattr(location, location.main)}": {", ".join(missing)}.',
                owner,
                location.main,
            )


def _missing_history_columns(location: LocationType, connection: Connection) -> list[str]:
    if not isinstance(location, RunHistoryLocation | ChangeHistoryLocation):
        return []
    return [n for n in location.needs if not location.allows_column(connection, n)]


def columns_are_allowed(draft: Draft) -> Iterator[Problem]:
    reported = set()
    for entry, at, dataset, column in _used_columns(draft):
        if dataset not in draft.tables or (dataset, column) in reported:
            continue
        table, connection = draft.tables[dataset]
        if not table.allows_column(connection.model, column):
            reported.add((dataset, column))
            yield entry.problem(
                f'"{connection.name}" does not allow column "{column}" of "{table.table}".',
                f"Ask the owner of {connection.document.name} to add {table.table}.{column}.",
                at,
            )


def _used_columns(draft: Draft) -> Iterator[tuple[Entry, DataPath, str, str]]:
    for name, (table, _) in draft.tables.items():
        if table.time_column:
            yield draft.datasets[name], ("data", "time_column"), name, table.time_column
    for p in draft.processes.values():
        for output, inputs in p.model.derives.items():
            dataset, _, column = output.partition(".")
            yield p, ("derives", output), dataset, column
            for i, source in enumerate(inputs):
                dataset, _, column = source.partition(".")
                yield p, ("derives", output, i), dataset, column
    for s in draft.systems.values():
        for i, group in enumerate(s.model.features):
            for j, column in enumerate(group.columns):
                yield s, ("features", i, "columns", j), group.from_, column


# --- Features ---


def features_have_one_start(draft: Draft) -> Iterator[Problem]:
    for s in draft.systems.values():
        seen: set[str] = set()
        for i, group in enumerate(s.model.features):
            renamed: dict[str, str] = {}
            for reported, column in group.rename.items():
                at = ("features", i, "rename", reported)
                if column not in group.columns:
                    yield s.problem(
                        f'"{column}" is not in "columns".', did_you_mean(column, group.columns), at
                    )
                elif column in renamed:
                    yield s.problem(f'"{column}" is renamed twice.', at=at)
                else:
                    renamed[column] = reported
            for j, column in enumerate(group.columns):
                feature = renamed.get(column, column)
                if feature in seen:
                    yield s.problem(
                        f'Feature "{feature}" is listed twice.',
                        "Each name can start in only one place. Remove or rename one.",
                        ("features", i, "columns", j),
                    )
                seen.add(feature)


# --- Warnings ---


def datasets_have_a_writer(draft: Draft) -> Iterator[Problem]:
    written = {name for p in draft.processes.values() for name in p.model.writes or ()}
    if written - draft.datasets.keys():
        return  # a typo in "writes" would make the real dataset look unwritten
    for d in draft.datasets.values():
        if not d.model.external and d.name not in written:
            yield d.problem(
                "No process writes this, so tracing stops here.",
                'Add the process, or "external: true" if that is intended.',
                severity=WARNING,
            )


def boxes_have_evidence(draft: Draft) -> Iterator[Problem]:
    with_evidence = {use.owner.name for use in draft.uses}
    for box in (*draft.datasets.values(), *draft.processes.values()):
        if box.name not in with_evidence:
            yield box.problem(
                "This has no evidence, so it cannot be checked.",
                "Say where to look with data, runs, changes, or logs.",
                severity=WARNING,
            )


def data_has_a_time(draft: Draft) -> Iterator[Problem]:
    for use, location, _ in draft.usable:
        has_field = "time_column" in type(location).model_fields
        if has_field and getattr(location, "time_column") is None:  # noqa: B009
            yield use.owner.problem(
                'Without "time_column", this cannot be compared with the past.',
                at=use.at,
                severity=WARNING,
            )


def systems_notify_someone(draft: Draft) -> Iterator[Problem]:
    for s in draft.systems.values():
        if not s.model.notify:
            yield s.problem('Without "notify", nobody is told about reports.', severity=WARNING)


def tools_can_be_used(draft: Draft) -> Iterator[Problem]:
    for c in draft.connections.values():
        tool = TOOLS.get(c.model.tool)
        if tool is None:
            continue
        if not tool.connector_built:
            yield c.problem(
                f'Polyidus cannot connect to "{c.model.tool}" yet.',
                "Boxes that use this connection will be reported as not checked.",
                ("tool",),
                WARNING,
            )
        elif c.model.auth.method in tool.auth - tool.auth_built:
            yield c.problem(
                f'Polyidus cannot log in to "{c.model.tool}" with "{c.model.auth.method}" yet.',
                "Boxes that use this connection will be reported as not checked.",
                ("auth",),
                WARNING,
            )


type Rule = Callable[[Draft], Iterable[Problem]]

RULES: tuple[Rule, ...] = (
    names_are_unique,
    names_exist,
    external_datasets_have_no_writer,
    precision_matches_arrows,
    connections_fit_their_tool,
    locations_fit_their_tool,
    locations_are_allowed,
    columns_are_allowed,
    features_have_one_start,
    datasets_have_a_writer,
    boxes_have_evidence,
    data_has_a_time,
    systems_notify_someone,
    tools_can_be_used,
)
