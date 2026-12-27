"""Starts from the fraud example, which works, and breaks one thing at a time."""

import re
import shutil
from pathlib import Path

from polyidus.config import LoadResult, load
from polyidus.config.problems import Problem, Severity

EXAMPLE = Path(__file__).parents[3] / "examples" / "fraud-config"

MAIN = "polyidus.yaml"
CONNECTIONS = "connections.yaml"
INGESTION = "pipelines/payments/ingestion.yaml"
CURRENCY = "pipelines/payments/currency.yaml"
FEATURES = "pipelines/features/user-features.yaml"
FRAUD = "systems/fraud.yaml"

SECRET = "hunter2"  # tests that paste a secret use this value


def error(file: str, line: int | None, where: str, message: str, hint: str | None = None):
    return Problem(Severity.ERROR, file, line, where, message, hint)


def warning(file: str, line: int | None, where: str, message: str, hint: str | None = None):
    return Problem(Severity.WARNING, file, line, where, message, hint)


class ConfigFolder:
    def __init__(self, path: Path):
        self.path = path
        shutil.copytree(EXAMPLE, path)

    def read(self, file: str) -> str:
        return (self.path / file).read_text(encoding="utf-8")

    def write(self, file: str, text: str) -> None:
        target = self.path / file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")

    def replace(self, file: str, old: str, new: str) -> None:
        text = self.read(file)
        assert text.count(old) == 1, f"{old!r} is in {file} {text.count(old)} times"
        self.write(file, text.replace(old, new))

    def remove_block(self, file: str, name: str) -> str:
        """Removes a box or connection, and returns its text."""
        text = self.read(file)
        match = re.search(rf"^  {name}:\n(?:   .*\n|\n)*", text, re.MULTILINE)
        assert match, f"{name} is not in {file}"
        self.write(file, text.replace(match[0], ""))
        return match[0]

    def line(self, file: str, text: str) -> int:
        """The first line that contains ``text``."""
        lines = self.read(file).splitlines()
        return next(i for i, line in enumerate(lines, 1) if text in line)

    def load(self, main: str = MAIN) -> LoadResult:
        result = load(self.path / main)
        # These hold for every config, so every test checks them.
        errors = [p for p in result.problems if p.severity is Severity.ERROR]
        assert (result.config is None) == bool(errors) == (result.failed_step is not None)
        assert SECRET not in repr(result)
        return result

    def new_problems(self) -> list[Problem]:
        """Without the "cannot connect yet" warnings, which the example always has."""
        return [p for p in self.load().problems if "cannot connect to" not in p.message]
