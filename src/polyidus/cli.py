"""The ``polyidus`` command."""

import argparse
import logging
import sys
from pathlib import Path

import uvicorn

from polyidus.config import Config, load
from polyidus.config.problems import did_you_mean
from polyidus.config.secrets import SecretError
from polyidus.core.trace import trace
from polyidus.render import (
    files_as_text,
    map_as_mermaid,
    place,
    problems_as_text,
    route_as_mermaid,
    route_as_text,
    without_tree_characters,
)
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
    graph = commands.add_parser("graph", parents=[shared], help="draw the map as Mermaid")
    graph.add_argument("--system", help="show only what leads to this model")
    graph.add_argument("--output", type=Path, help="write to this file instead of the screen")
    route = commands.add_parser("trace", parents=[shared], help="show the route from a feature")
    route.add_argument("system")
    route.add_argument("feature", help="the name that the drift tool reports")
    form = route.add_mutually_exclusive_group()
    form.add_argument("--details", action="store_true", help="show evidence, and what is unclear")
    form.add_argument("--output", type=Path, help="write a Mermaid diagram to this file")
    serve = commands.add_parser("serve", parents=[shared], help="run the drift-run endpoint")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if reconfigure := getattr(stream, "reconfigure", None):
            reconfigure(errors="replace")  # some Windows consoles cannot show every character
    match args.command:
        case "validate":
            return _validate(args.config)
        case "graph":
            return _graph(args.config, args.system, args.output)
        case "trace":
            return _trace(args.config, args.system, args.feature, args.details, args.output)
        case _:
            return _serve(args.config, args.host, args.port)


def _validate(path: Path) -> int:
    result = load(path)
    if text := problems_as_text(result):
        print(text)
    if result.config is None:
        return 1
    print(files_as_text(result))
    return 0


def _graph(path: Path, system: str | None, output: Path | None) -> int:
    config = _load_or_explain(path)
    if config is None or (system is not None and not _is_known(system, config)):
        return 1
    text = map_as_mermaid(config.map, system)
    if output is None:
        print(text)
        return 0
    return _write(output, text)


def _write(output: Path, text: str) -> int:
    try:
        # Always UTF-8, unlike ">" in some versions of PowerShell.
        output.write_text(text + "\n", encoding="utf-8", newline="\n")
    except OSError as e:
        return _fail(f"cannot write {output}: {e.strerror}")
    return 0


def _trace(path: Path, system: str, feature: str, details: bool, output: Path | None) -> int:
    config = _load_or_explain(path)
    if config is None or not _is_known(system, config):
        return 1
    start = config.map.start(system, feature)
    if start is None:
        features = config.map.systems[system].features
        if names := [name for name, column in features.items() if column.column == feature]:
            hint = f'The drift tool calls this "{names[0]}".'
        else:
            hint = did_you_mean(feature, features) or f"Its features are: {', '.join(features)}."
        return _fail(f'Unknown feature "{feature}" of "{system}". {hint}')
    route = trace(config.map, start)
    if output is not None:
        return _write(output, route_as_mermaid(route, feature))
    text = route_as_text(route, feature, details)
    try:
        text.encode(sys.stdout.encoding or "utf-8")
    except UnicodeEncodeError:
        text = without_tree_characters(text)
    print(text)
    return 0


def _is_known(system: str, config: Config) -> bool:
    if system in config.map.systems:
        return True
    known = config.map.systems
    hint = did_you_mean(system, known) or f"The systems are: {', '.join(known)}."
    _fail(f'Unknown system "{system}". {hint}')
    return False


def _load_or_explain(path: Path) -> Config | None:
    """The config, or None after showing its problems. Warnings are for ``validate``."""
    result = load(path)
    if result.config is None:
        print(problems_as_text(result), file=sys.stderr)
    return result.config


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


def _serve(path: Path, host: str, port: int) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    result = load(path)
    config = result.config
    if config is None:
        return _fail(problems_as_text(result))
    for p in result.problems:
        logger.warning("%s: %s: %s", place(p), p.where, p.message)
    try:
        store = SqliteStore(config.database)
    except StoreUnavailable as e:
        return _fail(f"cannot open database {config.database}: {e}")
    expected = {name: config.map.expected_features(name) for name in config.map.systems}
    try:
        app = create_app(config.submitters, DriftRunService(store, expected))
    except SecretError as e:
        return _fail(f"cannot start: {e}")
    uvicorn.run(app, host=host, port=port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
