"""polyidus serve: runs the drift-run endpoint."""

import argparse
import logging
import sys
from pathlib import Path

import uvicorn

from polyidus.config import load_config
from polyidus.store.sqlite import SqliteStore, StoreUnavailable
from polyidus.triggers.api import create_app
from polyidus.triggers.service import DriftRunService

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="polyidus")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the drift-run endpoint")
    serve.add_argument("--config", type=Path, default=Path("polyidus.yaml"))
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        config = load_config(args.config)
    except (OSError, ValueError) as e:
        print(f"cannot load {args.config}: {e}", file=sys.stderr)
        return 1
    for name, system in config.systems.items():
        if not system.drift_features:
            logger.warning("system %r has no drift_features; missing columns go unnoticed", name)
    try:
        store = SqliteStore(config.database)
    except StoreUnavailable as e:
        print(f"cannot open database {config.database}: {e}", file=sys.stderr)
        return 1
    app = create_app(config, DriftRunService(store, config))
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
