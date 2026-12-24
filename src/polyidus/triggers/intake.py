"""Turns a valid request into a DriftRun, using the parser for its tool."""

import logging
from typing import Protocol

from polyidus.core.drift import DriftRun

from .parsers import PARSERS
from .schemas import DriftRunRequest

logger = logging.getLogger(__name__)


class RunHandler(Protocol):
    """Receives each DriftRun. Storage and decision rules will plug in here."""

    def handle(self, run: DriftRun) -> None: ...


class LoggingHandler:
    """Stand-in until storage exists: runs are logged, not saved."""

    def handle(self, run: DriftRun) -> None:
        outcomes = {f.feature: f.outcome for f in run.features}
        logger.info("drift run %r for system %r: %s", run.run_id, run.system, outcomes)


def to_drift_run(req: DriftRunRequest) -> DriftRun:
    features = PARSERS[req.tool].parse(req.result, req.tool_version)
    return DriftRun(
        run_id=req.run_id,
        system=req.system,
        tool=req.tool,
        finished_at=req.finished_at,
        current=req.current,
        reference=req.reference,
        features=features,
        report_url=str(req.report_url) if req.report_url else None,
    )
