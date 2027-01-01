"""The ``polyidus`` command."""

import argparse
import logging
import sys
from pathlib import Path

import uvicorn

from polyidus.settings import SettingsError, load_settings
from polyidus.store.sqlite import SqliteStore, StoreUnavailable
from polyidus.triggers.api import create_app
from polyidus.triggers.service import DriftRunService


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="polyidus")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the drift-run endpoint")
    serve.add_argument("--settings", type=Path, default=Path("polyidus.yaml"))
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    return _serve(args.settings, args.host, args.port)


def _serve(path: Path, host: str, port: int) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        settings = load_settings(path)
        store = SqliteStore(settings.database)
        app = create_app(settings.submitters, DriftRunService(store))
    except SettingsError as e:
        return _fail(f"cannot start: {e}")
    except StoreUnavailable as e:
        return _fail(f"cannot open the database: {e}")
    uvicorn.run(app, host=host, port=port)
    return 0


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
