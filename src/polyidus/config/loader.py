"""Runs the steps in order. ``load`` is the only way to get a config."""

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType

from polyidus.core.system_map import (
    ColumnRef,
    Dataset,
    Location,
    Process,
    System,
    SystemMap,
)

from .files import Kind, SourceFile, find
from .models import (
    Connection,
    ConnectionsFile,
    LocationModel,
    MainFile,
    PipelineFile,
    SubmitterConfig,
    SystemFile,
    check,
)
from .problems import Problem, Step, has_errors, in_order
from .rules import RULES, AnyFile, Draft
from .yaml_reader import Document, read


@dataclass(frozen=True)
class Config:
    database: Path
    submitters: Mapping[str, SubmitterConfig]
    connections: Mapping[str, Connection]
    map: SystemMap
    fingerprint: str  # changes when any loaded file changes


@dataclass(frozen=True)
class LoadResult:
    config: Config | None  # None exactly when there is an error
    problems: list[Problem]
    files: list[SourceFile]
    failed_step: Step | None = None


_MODELS: dict[Kind, type[AnyFile]] = {
    Kind.CONNECTIONS: ConnectionsFile,
    Kind.PIPELINE: PipelineFile,
    Kind.SYSTEM: SystemFile,
}


def load(path: Path) -> LoadResult:
    """Never raises for a mistake in the config; an exception is a bug in Polyidus."""
    path = path.absolute()
    problems: list[Problem] = []
    files: list[SourceFile] = []

    def failed(step: Step) -> LoadResult:
        return LoadResult(None, in_order(problems), files, step)

    # The main config goes first, because it says where the other files are.
    main_document, found = read(path, path.name)
    problems += found
    if main_document is None:
        return failed(Step.READ if path.exists() else Step.FIND)
    main, found = check(MainFile, main_document.data, main_document)
    problems += found
    if main is None:
        return failed(Step.CHECK_ALONE)

    files, found = find(path.parent, main.paths, main_document)
    problems += found
    if has_errors(problems):
        return failed(Step.FIND)

    documents: list[tuple[SourceFile, Document]] = []
    for file in files:
        document, found = read(file.path, file.name)
        problems += found
        if document:
            documents.append((file, document))
    if has_errors(problems):
        return failed(Step.READ)

    checked: list[tuple[AnyFile, Document]] = []
    files = []
    for file, document in documents:
        model, found = check(_MODELS[file.kind], document.data, document)
        problems += found
        if model:
            checked.append((model, document))
            file = replace(file, contains=_contents(model))
        files.append(file)
    if has_errors(problems):
        return failed(Step.CHECK_ALONE)

    draft = Draft(main, main_document, checked)
    for rule in RULES:
        problems += rule(draft)
    if has_errors(problems):
        return failed(Step.CHECK_TOGETHER)

    config = Config(
        database=path.parent / main.database,
        submitters=MappingProxyType(main.submitters),
        connections=MappingProxyType({n: c.model for n, c in draft.connections.items()}),
        map=_build_map(draft),
        fingerprint=_fingerprint([main_document, *(d for _, d in documents)]),
    )
    return LoadResult(config, in_order(problems), files)


def _contents(model: AnyFile) -> dict[str, int]:
    counts = {f: len(getattr(model, f)) for f in type(model).model_fields if f != "version"}
    return {section: n for section, n in counts.items() if n}


def _fingerprint(documents: Iterable[Document]) -> str:
    digest = hashlib.sha256()
    for d in sorted(documents, key=lambda d: d.name):
        for part in (d.name, d.text):
            data = part.encode()
            digest.update(len(data).to_bytes(8))  # so that parts cannot run together
            digest.update(data)
    return f"sha256:{digest.hexdigest()}"


# --- Step 5: build. Runs only when there are no errors, so nothing is checked again. ---


def _build_map(draft: Draft) -> SystemMap:
    datasets = {
        name: Dataset(
            name=name,
            external=d.model.external,
            data=_location(d.model.data) if d.model.data else None,
            changes=_locations(d.model.changes),
            owner=d.model.owner,
            description=d.model.description,
        )
        for name, d in sorted(draft.datasets.items())
    }
    processes = {
        name: Process(
            name=name,
            reads=tuple(p.model.reads or ()),
            writes=tuple(p.model.writes or ()),
            covers=MappingProxyType(p.model.covers),
            derives=MappingProxyType(
                {
                    _column(output): tuple(_column(i) for i in inputs)
                    for output, inputs in p.model.derives.items()
                }
            ),
            runs=_locations(p.model.runs),
            changes=_locations(p.model.changes),
            logs=_locations(p.model.logs),
            owner=p.model.owner,
            description=p.model.description,
        )
        for name, p in sorted(draft.processes.items())
    }
    systems = {}
    for name, s in sorted(draft.systems.items()):
        features = {}
        for group in s.model.features:
            reported = {column: feature for feature, column in group.rename.items()}
            for column in group.columns:
                features[reported.get(column, column)] = ColumnRef(group.from_, column)
        systems[name] = System(name, MappingProxyType(features), _locations(s.model.notify))
    return SystemMap(
        MappingProxyType(datasets), MappingProxyType(processes), MappingProxyType(systems)
    )


def _column(text: str) -> ColumnRef:
    dataset, _, column = text.partition(".")
    return ColumnRef(dataset, column)


def _location(model: LocationModel) -> Location:
    return Location(model.connection, MappingProxyType(model.fields))


def _locations(models: list[LocationModel] | None) -> tuple[Location, ...]:
    return tuple(_location(m) for m in models or ())
