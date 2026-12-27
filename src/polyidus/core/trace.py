"""Walks the map backward from a drifted column. Reads no data and prints nothing.

``step_back`` is one step. An investigation will use it too, checking real data between
steps, so the route that a user sees is the one that an investigation follows.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import timedelta

from .system_map import ColumnRef, Dataset, Process, SystemMap


@dataclass(frozen=True)
class Hop:
    """A process that wrote a column, and what it was made from."""

    process: Process
    inputs: tuple[ColumnRef, ...]
    precise: bool  # False: "derives" does not say, so every input is included


@dataclass(frozen=True)
class Source:
    """One dataset that a process read, as seen from one of its results."""

    dataset: str
    columns: tuple[str, ...] | None  # None: any column
    reach: timedelta | None  # how far back along this branch. None: it only leads back


@dataclass(frozen=True)
class ProcessStep:
    process: Process
    sources: tuple[Source, ...]


@dataclass(frozen=True)
class DatasetStep:
    dataset: Dataset
    columns: tuple[str, ...] | None  # None: any column
    reach: timedelta  # how far back its data could matter: the longest of its branches
    written_by: tuple[ProcessStep, ...]


@dataclass(frozen=True)
class Route:
    """Every box that could have caused a drift, once each."""

    start: ColumnRef
    datasets: Mapping[str, DatasetStep]  # the start is first
    every_input: tuple[str, ...]  # processes whose inputs are all followed
    latest_only: tuple[str, ...]  # processes with an input that "covers" does not give

    @property
    def boxes(self) -> frozenset[str]:
        writers = {w.process.name for step in self.datasets.values() for w in step.written_by}
        return frozenset(self.datasets) | writers


def step_back(system_map: SystemMap, column: ColumnRef) -> tuple[Hop, ...]:
    """What wrote ``column``, and from what?"""
    writers = system_map.writers(column.dataset)
    # If some writers list the column, the others write different columns.
    writers = tuple(w for w in writers if column in w.derives) or writers
    return tuple(
        Hop(w, w.derives[column], precise=True)
        if column in w.derives
        else Hop(w, tuple(ColumnRef(name, None) for name in w.reads), precise=False)
        for w in writers
    )


def trace(system_map: SystemMap, start: ColumnRef) -> Route:
    """Repeats ``step_back`` until nothing is left to follow."""
    hops, order = _walk(system_map, start)

    # Each column comes after everything that leads to it, so its reach is final by then.
    reach = dict.fromkeys(order, timedelta())
    position = {column: i for i, column in enumerate(order)}

    def reach_through(column: ColumnRef, hop: Hop, source: ColumnRef) -> timedelta | None:
        if position[source] <= position[column]:
            return None  # it leads back: a loop
        return reach[column] + hop.process.covers.get(source.dataset, timedelta())

    for column in order:
        for hop in hops[column]:
            for source in hop.inputs:
                if (through := reach_through(column, hop, source)) is not None:
                    reach[source] = max(reach[source], through)

    def writers_of(columns: list[ColumnRef]) -> tuple[ProcessStep, ...]:
        """One step per process, and one source per dataset, however many columns."""
        processes: dict[str, Process] = {}
        used: dict[str, dict[str, list[tuple[ColumnRef, timedelta | None]]]] = {}
        for column in columns:
            for hop in hops[column]:
                processes[hop.process.name] = hop.process
                sources = used.setdefault(hop.process.name, {})
                for source in hop.inputs:
                    through = reach_through(column, hop, source)
                    sources.setdefault(source.dataset, []).append((source, through))
        return tuple(
            ProcessStep(
                process,
                tuple(
                    Source(
                        dataset,
                        _names([column for column, _ in found]),
                        max((through for _, through in found if through is not None), default=None),
                    )
                    for dataset, found in used[name].items()
                ),
            )
            for name, process in processes.items()
        )

    by_dataset: dict[str, list[ColumnRef]] = {}
    for column in order:
        by_dataset.setdefault(column.dataset, []).append(column)
    all_hops = [hop for column in order for hop in hops[column]]
    return Route(
        start=start,
        datasets={
            name: DatasetStep(
                dataset=system_map.datasets[name],
                columns=_names(columns),
                reach=max(reach[c] for c in columns),
                written_by=writers_of(columns),
            )
            for name, columns in by_dataset.items()
        },
        every_input=_unique(h.process.name for h in all_hops if h.inputs and not h.precise),
        latest_only=_unique(
            h.process.name
            for h in all_hops
            if any(source.dataset not in h.process.covers for source in h.inputs)
        ),
    )


def upstream(system_map: SystemMap, system: str) -> frozenset[str]:
    """The names of the boxes that lead to a model's features."""
    starts = system_map.systems[system].features.values()
    return frozenset().union(*(trace(system_map, start).boxes for start in starts))


def _walk(
    system_map: SystemMap, start: ColumnRef
) -> tuple[dict[ColumnRef, tuple[Hop, ...]], list[ColumnRef]]:
    """Every column that leads to ``start``. In the order, a source comes after its results.

    A source can come earlier only if it leads back to a column that led to it.
    """
    hops = {start: step_back(system_map, start)}
    finished: list[ColumnRef] = []
    # A list instead of recursion, so that a very long pipeline cannot exceed Python's limit.
    open_columns = [(start, _sources(hops[start]))]
    while open_columns:
        column, sources = open_columns[-1]
        for source in sources:
            if source not in hops:
                hops[source] = step_back(system_map, source)
                open_columns.append((source, _sources(hops[source])))
                break
        else:
            finished.append(column)
            open_columns.pop()
    return hops, finished[::-1]


def _sources(hops: tuple[Hop, ...]) -> Iterator[ColumnRef]:
    # Reversed, because the finished order is reversed too. Boxes then keep the config's order.
    return iter([source for hop in reversed(hops) for source in reversed(hop.inputs)])


def _names(columns: list[ColumnRef]) -> tuple[str, ...] | None:
    names = [c.column for c in columns if c.column is not None]
    return tuple(dict.fromkeys(names)) if len(names) == len(columns) else None


def _unique(names: Iterator[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(names))
