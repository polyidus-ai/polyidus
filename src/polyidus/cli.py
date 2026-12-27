"""The ``polyidus`` command."""

import argparse
import logging
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import TextIO

import uvicorn

from polyidus.config import LoadResult, load
from polyidus.config.problems import Problem, Severity, Step
from polyidus.config.secrets import SecretError
from polyidus.store.sqlite import SqliteStore, StoreUnavailable
from polyidus.triggers.api import create_app
from polyidus.triggers.service import DriftRunService

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="polyidus")
    commands = parser.add_subparsers(dest="command", required=True)
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--config", type=Path, default=Path("polyidus.yaml"))

    commands.add_parser("validate", parents=[shared], help="check the configuration files")
    serve = commands.add_parser("serve", parents=[shared], help="run the drift-run endpoint")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if reconfigure := getattr(stream, "reconfigure", None):
            reconfigure(errors="replace")  # some Windows consoles cannot show every character
    if args.command == "validate":
        return _validate(args.config)
    return _serve(args.config, args.host, args.port)


def _validate(path: Path) -> int:
    result = load(path)
    _show_problems(result, sys.stdout)
    if result.config is None:
        return 1
    width = max(len(f.name) for f in result.files)
    for file in result.files:
        contents = ", ".join(_count(n, section) for section, n in file.contains.items())
        print(f"{file.kind:<12} {file.name:<{width}}  {contents or 'nothing'}")
    print(f"\nThe configuration is valid. {_count(len(result.problems), 'warnings')}.")
    return 0


def _serve(path: Path, host: str, port: int) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    result = load(path)
    config = result.config
    if config is None:
        _show_problems(result, sys.stderr)
        return 1
    for p in result.problems:
        logger.warning("%s: %s: %s", _place(p), p.where, p.message)
    try:
        store = SqliteStore(config.database)
    except StoreUnavailable as e:
        print(f"cannot open database {config.database}: {e}", file=sys.stderr)
        return 1
    expected = {name: config.map.expected_features(name) for name in config.map.systems}
    try:
        app = create_app(config.submitters, DriftRunService(store, expected))
    except SecretError as e:
        print(f"cannot start: {e}", file=sys.stderr)
        return 1
    uvicorn.run(app, host=host, port=port)
    return 0


def _show_problems(result: LoadResult, out: TextIO) -> None:
    for p in result.problems:
        label = "ERROR" if p.severity is Severity.ERROR else "WARN "
        print(f"{label}  {_place(p)}  {_printable(p.where)}".rstrip(), file=out)
        print(f"       {_printable(p.message)}", file=out)
        if p.hint:
            print(f"       {_printable(p.hint)}", file=out)
        print(file=out)
    if result.config is None:
        errors = _of(result.problems, Severity.ERROR)
        warnings = _of(result.problems, Severity.WARNING)
        summary = _count(errors, "errors")
        if warnings:
            summary += f", {_count(warnings, 'warnings')}"
        if result.failed_step is not Step.CHECK_TOGETHER:
            summary += ". Checks between files were skipped; fix this and run again"
        print(f"{summary}.", file=out)


def _place(p: Problem) -> str:
    return _printable(f"{p.file}:{p.line}" if p.line else p.file)


def _printable(text: str) -> str:
    """Text from the files could contain codes that control the terminal."""
    return "".join(c if c.isprintable() else "?" for c in text)


def _of(problems: Iterable[Problem], severity: Severity) -> int:
    return sum(p.severity is severity for p in problems)


def _count(n: int, plural: str) -> str:
    singular = {"processes": "process"}.get(plural, plural.removesuffix("s"))
    return f"{n} {singular if n == 1 else plural}"


if __name__ == "__main__":
    sys.exit(main())
