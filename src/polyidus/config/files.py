"""Step 1: finds the files that ``paths`` points to."""

import glob
import os
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from .models import PathsModel
from .problems import Problem, Severity
from .yaml_reader import DataPath, Document


class Kind(StrEnum):
    CONNECTIONS = "connections"
    PIPELINE = "pipeline"
    SYSTEM = "system"


@dataclass(frozen=True)
class SourceFile:
    name: str  # relative to the main config, with "/" on every machine
    kind: Kind
    path: Path = field(compare=False)
    contains: Mapping[str, int] = field(default_factory=dict)  # {"datasets": 2}


def find(base: Path, paths: PathsModel, main: Document) -> tuple[list[SourceFile], list[Problem]]:
    finder = _Finder(base, main, [_as_regex(p) for p in paths.exclude or ()])
    finder.add_single(paths.connections)
    finder.add_all(paths.pipelines, Kind.PIPELINE, "pipelines")
    finder.add_all(paths.systems, Kind.SYSTEM, "systems")
    return sorted(finder.found.values(), key=lambda f: f.name), finder.problems


class _Finder:
    def __init__(self, base: Path, main: Document, exclude: list[re.Pattern[str]]):
        self._base = base
        self._main = main
        self._exclude = exclude
        self.found: dict[Path, SourceFile] = {}  # by real path, so each is loaded once
        self.problems: list[Problem] = []

    def add_single(self, listed: str) -> None:
        at = ("paths", "connections")
        path = self._base / listed
        if not path.exists():
            self._error(at, f'"{listed}" does not exist.')
        elif not path.is_file():
            self._error(at, f'"{listed}" is a folder. There is exactly one connections file.')
        elif path.suffix != ".yaml":
            self._error(at, f'"{listed}" must end in .yaml.')
        else:
            self._add(path, Kind.CONNECTIONS, at)

    def add_all(self, listed: list[str], kind: Kind, field_name: str) -> None:
        for i, pattern in enumerate(listed):
            at = ("paths", field_name, i)
            if not glob.has_magic(pattern):
                matches = [self._base / pattern]
                if not matches[0].exists():
                    self._error(at, f'"{pattern}" does not exist.')
                    continue
            else:
                matches = self._expand(pattern, at)
                if not matches:
                    self._error(at, f'"{pattern}" matches nothing.')
                    continue
            for path in matches:
                self._add_match(path, pattern, kind, at)

    def _expand(self, pattern: str, at: DataPath) -> list[Path]:
        # The part before the first wildcard is the folder that matches must stay in.
        parts = re.split(r"[\\/]", pattern)
        fixed = next(i for i, part in enumerate(parts) if glob.has_magic(part))
        root = (self._base / "/".join([*parts[:fixed], ""])).resolve()
        names = glob.glob(pattern, root_dir=self._base, recursive=True)
        return [p for n in sorted(names) if self._is_inside(p := self._base / n, root, at)]

    def _add_match(self, path: Path, pattern: str, kind: Kind, at: DataPath) -> None:
        if path.is_file():
            if path.suffix == ".yaml":
                if not self._is_excluded(path):
                    self._add(path, kind, at)
            elif not glob.has_magic(pattern):
                self._error(at, f'"{pattern}" must end in .yaml.')
            return
        seen_any = False
        for file in self._walk(path, path.resolve(), at, {path.resolve()}):
            if file.suffix == ".yaml":
                seen_any = True
                self._add(file, kind, at)
            elif file.suffix == ".yml":
                seen_any = True
                self._warn(at, f'"{self._name(file)}" is not loaded.', "Rename it to end in .yaml.")
        if not seen_any:
            self._warn(at, f'"{self._name(path)}" contains no config files.')

    def _walk(self, folder: Path, root: Path, at: DataPath, seen: set[Path]) -> Iterator[Path]:
        try:
            entries = sorted(folder.iterdir())
        except OSError as e:
            self._error(at, f'"{self._name(folder)}" cannot be opened: {e.strerror}.')
            return
        for entry in entries:
            if entry.name.startswith(".") or self._is_excluded(entry):
                continue
            if not self._is_inside(entry, root, at):
                continue
            if entry.is_dir():
                if (real := entry.resolve()) not in seen:  # a link may lead back to a parent
                    seen.add(real)
                    yield from self._walk(entry, root, at, seen)
            elif entry.is_file():
                yield entry

    def _is_inside(self, path: Path, root: Path, at: DataPath) -> bool:
        if path.resolve().is_relative_to(root):
            return True
        self._error(at, f'"{self._name(path)}" is a link that leads outside its folder.')
        return False

    def _is_excluded(self, path: Path) -> bool:
        name = self._name(path)
        return any(r.fullmatch(name) for r in self._exclude)

    def _add(self, path: Path, kind: Kind, at: DataPath) -> None:
        real = path.resolve()
        existing = self.found.setdefault(real, SourceFile(self._name(path), kind, path))
        if existing.kind is not kind:
            self._error(
                at,
                f'"{existing.name}" is listed as two kinds of file: '
                f"{existing.kind.value} and {kind.value}.",
                "Keep each kind in its own folder.",
            )

    def _name(self, path: Path) -> str:
        try:
            return Path(os.path.relpath(path, self._base)).as_posix()
        except ValueError:  # another drive on Windows
            return path.as_posix()

    def _error(self, at: DataPath, message: str, hint: str | None = None) -> None:
        self.problems.append(self._main.problem(at, message, hint))

    def _warn(self, at: DataPath, message: str, hint: str | None = None) -> None:
        self.problems.append(self._main.problem(at, message, hint, Severity.WARNING))


def _as_regex(pattern: str) -> re.Pattern[str]:
    """``*`` stays within one name; ``**`` matches any number of folders."""
    result = ""
    for token in re.findall(r"\*\*/|/\*\*$|\*\*|\*|[^*]+?(?=/\*\*$|\*|$)", pattern.rstrip("/")):
        match token:
            case "**/":
                result += "(?:.*/)?"
            case "/**":
                result += "(?:/.*)?"
            case "**":
                result += ".*"
            case "*":
                result += "[^/]*"
            case _:
                result += re.escape(token)
    return re.compile(result)
