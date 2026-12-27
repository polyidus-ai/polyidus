"""Turns results into text. Nothing here prints, or decides what is true."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta

from polyidus.config import LoadResult
from polyidus.config.problems import Problem, Severity, Step
from polyidus.core.system_map import Dataset, Process, SystemMap
from polyidus.core.trace import ProcessStep, Route, upstream

# --- validate ---


def problems_as_text(result: LoadResult) -> str:
    """Every problem, then a count if the config cannot be used."""
    lines = []
    for p in result.problems:
        label = "ERROR" if p.severity is Severity.ERROR else "WARN "
        lines.append(f"{label}  {place(p)}  {_printable(p.where)}".rstrip())
        lines += [f"       {_printable(text)}" for text in (p.message, p.hint) if text]
        lines.append("")
    if result.config is None:
        summary = _count(_number_of(result.problems, Severity.ERROR), "errors")
        if warnings := _number_of(result.problems, Severity.WARNING):
            summary += f", {_count(warnings, 'warnings')}"
        if result.failed_step is not Step.CHECK_TOGETHER:
            summary += ". Checks between files were skipped; fix this and run again"
        lines.append(f"{summary}.")
    return "\n".join(lines)


def files_as_text(result: LoadResult) -> str:
    """What was loaded from where."""
    width = max(len(f.name) for f in result.files)
    lines = []
    for file in result.files:
        contents = ", ".join(_count(n, section) for section, n in file.contains.items())
        lines.append(f"{file.kind:<12} {file.name:<{width}}  {contents or 'nothing'}")
    warnings = _count(len(result.problems), "warnings")
    return "\n".join([*lines, "", f"The configuration is valid. {warnings}."])


def place(p: Problem) -> str:
    return _printable(f"{p.file}:{p.line}" if p.line else p.file)


def _printable(text: str) -> str:
    """Text from the files could contain codes that control the terminal."""
    return "".join(c if c.isprintable() else "?" for c in text)


def _number_of(problems: Iterable[Problem], severity: Severity) -> int:
    return sum(p.severity is severity for p in problems)


def _count(n: int, plural: str) -> str:
    singular = {"processes": "process"}.get(plural, plural.removesuffix("s"))
    return f"{n} {singular if n == 1 else plural}"


# --- trace ---


@dataclass
class _Row:
    text: str  # with the tree lines before it
    reach: str = ""
    note: str = ""


def route_as_text(route: Route, feature: str, details: bool = False) -> str:
    """The route as a tree. Each line is a dataset; below it is what it was made from."""
    rows: list[_Row] = []
    line_of: dict[str, int] = {}
    elsewhere: list[tuple[int, str]] = []  # lines whose sources are on another branch
    branch = _longest_branches(route)
    start = route.start.dataset
    asked = (route.start.column,) if route.start.column else None

    def dataset(name: str, columns: tuple[str, ...] | None, reach: str) -> _Row:
        text = name + (" (any column)" if columns is None else "." + ", .".join(columns))
        return _Row(text + _evidence(route.datasets[name].dataset, details), reach)

    # Each item: the dataset, lines before it, lines before what is below it, its row, and
    # whether its sources belong here. A list instead of recursion, for long pipelines.
    waiting = [(start, "", "", dataset(start, asked, ""), True)]
    while waiting:
        name, before, below, row, is_here = waiting.pop()
        step = route.datasets[name]
        row.text = before + row.text
        rows.append(row)
        if step.dataset.external:
            row.note = "outside source"
            continue
        if not step.written_by:
            row.note = "nothing writes this"
            continue
        if not is_here:
            elsewhere.append((len(rows) - 1, name))
            continue
        line_of[name] = len(rows) - 1
        row.note = f"made by {_makers(step.written_by, details)}"

        found = []
        for writer in step.written_by:
            for source in writer.sources:
                here = branch.get(source.dataset) == (name, writer.process.name)
                columns = route.datasets[source.dataset].columns if here else source.columns
                child = dataset(source.dataset, columns, _duration(source.reach))
                if len(step.written_by) > 1:
                    child.text += f"  <- {writer.process.name}"
                found.append((source.dataset, child, here))
        items = []
        for i, (child_name, child, here) in enumerate(found):
            last = i == len(found) - 1
            items.append(
                (
                    child_name,
                    below + ("└─ " if last else "├─ "),
                    below + ("   " if last else "│  "),
                    child,
                    here,
                )
            )
        waiting += reversed(items)

    for line, name in elsewhere:
        rows[line].note = f"see {name} {'above' if line_of[name] < line else 'below'}"

    text_width = max(len(r.text) for r in rows)
    reach_width = max(len(r.reach) for r in rows)
    lines = [f"{r.text:<{text_width}}   {r.reach:>{reach_width}}   {r.note}".rstrip() for r in rows]
    notes = _less_certain(route) if details else []
    return "\n".join(_printable(line) for line in [feature, "", *lines, *notes])


def _longest_branches(route: Route) -> dict[str, tuple[str, str]]:
    """For each dataset, the branch where its own sources are shown: the longest one.

    Only branches from an earlier dataset count. There is always one, and it means that
    following the branches back always ends at the start.
    """
    position = {name: i for i, name in enumerate(route.datasets)}
    best: dict[str, tuple[timedelta, tuple[str, str]]] = {}
    for name, step in route.datasets.items():
        for writer in step.written_by:
            for source in writer.sources:
                if source.reach is None or position[source.dataset] <= position[name]:
                    continue
                if source.dataset not in best or source.reach > best[source.dataset][0]:
                    best[source.dataset] = (source.reach, (name, writer.process.name))
    return {name: found for name, (_, found) in best.items()}


def _makers(writers: tuple[ProcessStep, ...], details: bool) -> str:
    return " and ".join(w.process.name + _evidence(w.process, details) for w in writers)


def _evidence(box: Dataset | Process, details: bool) -> str:
    if not details:
        return ""
    kinds = ("data", "changes") if isinstance(box, Dataset) else ("runs", "changes", "logs")
    return f" [{', '.join(kind for kind in kinds if getattr(box, kind)) or 'nothing to check'}]"


def _less_certain(route: Route) -> list[str]:
    notes = []
    if route.every_input:
        notes.append(
            f'  "derives" does not say what these use, so every input is followed: '
            f"{', '.join(route.every_input)}."
        )
    if route.latest_only:
        notes.append(
            f'  "covers" does not say how much these use, so only the latest is assumed: '
            f"{', '.join(route.latest_only)}."
        )
    return ["", "Less certain:", *notes] if notes else []


def _duration(period: timedelta | None) -> str:
    if period is None:
        return "loops back"
    minutes = int(period.total_seconds()) // 60
    parts = (minutes // 1440, "days"), (minutes % 1440 // 60, "hours"), (minutes % 60, "minutes")
    return " ".join(_count(n, unit) for n, unit in parts if n) or "latest"


def without_tree_characters(text: str) -> str:
    """For consoles that cannot show the lines of the tree."""
    return text.replace("├─", "|-").replace("└─", "`-").replace("│", "|")


def route_as_mermaid(route: Route, feature: str) -> str:
    """The route as a Mermaid flowchart, with the time on each arrow."""
    processes = {w.process.name: w for step in route.datasets.values() for w in step.written_by}
    read: dict[tuple[str, str], list[timedelta | None]] = {}
    written = []
    for name, step in route.datasets.items():
        for w in step.written_by:
            written.append(f"  {_id('b', w.process.name)} --> {_id('b', name)}")
            for source in w.sources:
                read.setdefault((source.dataset, w.process.name), []).append(source.reach)

    label = _printable(feature).replace('"', "#quot;")
    lines = ["flowchart LR"]
    lines += [f'  {_id("b", name)}[("{name}")]' for name in route.datasets]
    lines += [f'  {_id("b", name)}["{name}"]' for name in processes]
    lines.append(f'  feature(["{label}"])')
    for (name, process), found in read.items():
        longest = max((r for r in found if r is not None), default=None)
        arrow = "-.->" if longest is None else "-->"
        lines.append(f'  {_id("b", name)} {arrow}|"{_duration(longest)}"| {_id("b", process)}')
    lines += [*written, f"  {_id('b', route.start.dataset)} --> feature"]
    return "\n".join([*lines, *_external_style(s.dataset for s in route.datasets.values())])


# --- graph ---


def map_as_mermaid(system_map: SystemMap, system: str | None = None) -> str:
    """A Mermaid flowchart of everything, or only of what leads to one model.

    It contains names and nothing else, so it can be shared.
    """
    only = None if system is None else upstream(system_map, system)
    datasets = [d for d in system_map.datasets.values() if only is None or d.name in only]
    processes = [p for p in system_map.processes.values() if only is None or p.name in only]
    systems = [s for s in system_map.systems.values() if system in (None, s.name)]
    names = {d.name for d in datasets}

    lines = ["flowchart LR"]
    lines += [f'  {_id("b", d.name)}[("{d.name}")]' for d in datasets]
    lines += [f'  {_id("b", p.name)}["{p.name}"]' for p in processes]
    lines += [f'  {_id("s", s.name)}(["{s.name}"])' for s in systems]
    for p in processes:
        lines += [f"  {_id('b', n)} --> {_id('b', p.name)}" for n in p.reads if n in names]
        lines += [f"  {_id('b', p.name)} --> {_id('b', n)}" for n in p.writes if n in names]
    for s in systems:
        sources = dict.fromkeys(start.dataset for start in s.features.values())
        lines += [f"  {_id('b', n)} --> {_id('s', s.name)}" for n in sources if n in names]
    return "\n".join([*lines, *_external_style(datasets)])


def _external_style(datasets: Iterable[Dataset]) -> list[str]:
    external = [_id("b", d.name) for d in datasets if d.external]
    if not external:
        return []
    return [
        "  classDef external stroke-dasharray: 5 5",
        f"  class {','.join(external)} external",
    ]


def _id(prefix: str, name: str) -> str:
    # A name alone could be a Mermaid keyword, such as "end". Names never contain "_".
    return f"{prefix}_{name.replace('-', '_')}"
