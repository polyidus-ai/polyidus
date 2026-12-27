"""What is wrong with a config, as data. Checks return problems instead of raising."""

from collections.abc import Iterable
from dataclasses import dataclass
from difflib import get_close_matches
from enum import StrEnum


class Severity(StrEnum):
    ERROR = "error"  # wrong or unsafe; Polyidus will not start
    WARNING = "warning"  # valid but incomplete


class Step(StrEnum):
    FIND = "find"
    READ = "read"
    CHECK_ALONE = "check_alone"
    CHECK_TOGETHER = "check_together"


@dataclass(frozen=True)
class Problem:
    severity: Severity
    file: str  # relative to the main config, with "/" on every machine
    line: int | None
    where: str  # "convert-currency.reads"
    message: str
    hint: str | None = None


def has_errors(problems: Iterable[Problem]) -> bool:
    return any(p.severity is Severity.ERROR for p in problems)


def in_order(problems: Iterable[Problem]) -> list[Problem]:
    """Errors first, so that warnings never hide one; then by place."""
    return sorted(
        problems,
        key=lambda p: (p.severity is not Severity.ERROR, p.file, p.line or 0, p.where, p.message),
    )


def did_you_mean(name: str, known: Iterable[str]) -> str | None:
    matches = get_close_matches(name, sorted(known), n=1)
    return f'Did you mean "{matches[0]}"?' if matches else None
