"""Step 2: turns one file into plain data, and remembers the line of everything.

PyYAML's safe loader cannot run code, but it forgets line numbers, keeps only the last of
two repeated keys, and expands aliases. This reader fixes all three.
"""

from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .problems import Problem, Severity

MAX_BYTES = 1024 * 1024

type DataPath = tuple[str | int, ...]  # ("processes", "convert-currency", "reads", 1)

# These sections hold named entries, so the name alone says where a problem is.
_SECTIONS = {"datasets", "processes", "systems", "connections", "submitters"}


@dataclass(frozen=True)
class Document:
    name: str  # as shown to the user
    text: str
    data: Any
    lines: Mapping[DataPath, int]

    def line(self, path: DataPath) -> int:
        """The line of ``path``, or of its closest parent if it is not in the file."""
        while path and path not in self.lines:
            path = path[:-1]
        return self.lines.get(path, 1)

    def problem(
        self,
        path: DataPath,
        message: str,
        hint: str | None = None,
        severity: Severity = Severity.ERROR,
    ) -> Problem:
        shown = path[1:] if len(path) > 1 and path[0] in _SECTIONS else path
        where = ".".join(str(p) for p in shown if not isinstance(p, int))
        return Problem(severity, self.name, self.line(path), where, message, hint)


class _Rejected(Exception):
    def __init__(self, line: int, message: str, hint: str | None = None):
        self.line, self.message, self.hint = line, message, hint


class _Loader(yaml.SafeLoader):
    def compose_node(self, parent: Any, index: Any) -> Any:
        event: Any = self.peek_event()
        if getattr(event, "anchor", None) is not None:  # set for anchors and aliases
            raise _Rejected(
                event.start_mark.line + 1,
                "YAML anchors (&) and aliases (*) are not allowed.",
                "Write the value out in full, or add quotes if it is text.",
            )
        return super().compose_node(parent, index)


@dataclass
class _Walker:
    """Builds the data from YAML nodes, noting the line of each part."""

    loader: _Loader
    name: str
    lines: dict[DataPath, int] = field(default_factory=dict)
    problems: list[Problem] = field(default_factory=list)

    def build(self, node: yaml.Node, path: DataPath) -> Any:
        if isinstance(node, yaml.MappingNode) and node.tag == "tag:yaml.org,2002:map":
            return self._mapping(node, path)
        if isinstance(node, yaml.SequenceNode) and node.tag == "tag:yaml.org,2002:seq":
            items = []
            for i, item in enumerate(node.value):
                self.lines[(*path, i)] = _line(item)
                items.append(self.build(item, (*path, i)))
            return items
        return self._scalar(node)

    def _mapping(self, node: yaml.MappingNode, path: DataPath) -> dict[Any, Any]:
        result: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = self._scalar(key_node)
            if not isinstance(key, str):
                raise _Rejected(
                    _line(key_node), "Names and fields must be text.", "Add quotes around it."
                )
            here = (*path, key)
            if key in result:
                self.problems.append(
                    Problem(
                        Severity.ERROR,
                        self.name,
                        _line(key_node),
                        key,
                        f'"{key}" is written twice.',
                        f"It is already on line {self.lines[here]}.",
                    )
                )
                continue
            self.lines[here] = _line(key_node)
            result[key] = self.build(value_node, here)
        return result

    def _scalar(self, node: yaml.Node) -> Hashable:
        if not isinstance(node, yaml.ScalarNode):
            raise _Rejected(_line(node), "This kind of YAML value is not allowed.")
        try:
            return self.loader.construct_object(node)
        except (yaml.YAMLError, ValueError) as e:  # an unknown tag, or an impossible date
            raise _Rejected(
                _line(node), "This value cannot be read.", "If it is text, add quotes."
            ) from e


def _line(node: yaml.Node) -> int:
    return node.start_mark.line + 1


def read(path: Path, name: str) -> tuple[Document | None, list[Problem]]:
    """The document, or the problems that prevented reading it."""

    def failed(message: str, hint: str | None = None, line: int | None = None):
        return None, [Problem(Severity.ERROR, name, line, "", message, hint)]

    try:
        with path.open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return failed("File not found.")
    except OSError as e:
        return failed(f"The file cannot be opened: {e.strerror}.")
    if len(raw) > MAX_BYTES:
        return failed("The file is larger than 1 MB.", "Split it into several files.")
    try:
        text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return failed("The file is not UTF-8 text.", "Save it with UTF-8 encoding.")

    try:
        loader = _Loader(text)
        node = loader.get_single_node()
        walker = _Walker(loader, name)
        data = walker.build(node, ()) if node else {}
    except _Rejected as e:
        return failed(e.message, e.hint, e.line)
    except yaml.YAMLError as e:
        return failed(*_explain(e))
    except RecursionError:
        return failed("The file is nested too deeply.")
    if walker.problems:
        return None, walker.problems
    return Document(name, text, data, walker.lines), []


def _explain(e: yaml.YAMLError) -> tuple[str, str | None, int | None]:
    mark = getattr(e, "problem_mark", None)
    line = mark.line + 1 if mark else None
    detail = getattr(e, "problem", None) or "it contains characters that are not allowed"
    context = getattr(e, "context", None) or ""
    if "'\\t'" in detail:
        return "Tabs cannot be used for indentation.", "Use spaces.", line
    if "single document" in context:
        return "The file contains more than one YAML document.", 'Remove the "---" line.', line
    if "alias" in context:
        return 'Text that starts with "*" needs quotes.', 'Write it as "*".', line
    return f"The YAML is not valid: {detail}.", None, line
