"""Turns a valid request into a DriftRun, using the parser for its tool."""

from collections.abc import Iterable

from polyidus.core.drift import DriftRun, FeatureDrift

from .parsers import PARSERS
from .schemas import DriftRunRequest


def to_drift_run(req: DriftRunRequest) -> DriftRun:
    return DriftRun(
        run_id=req.run_id,
        system=req.system,
        tool=req.tool,
        finished_at=req.finished_at,
        current=req.current,
        reference=req.reference,
        features=PARSERS[req.tool].parse(req.result, req.tool_version),
        report_url=str(req.report_url) if req.report_url else None,
    )


def add_missing(run: DriftRun, expected: Iterable[str]) -> DriftRun:
    """Adds each ``expected`` feature that the tool did not report, as "missing"."""
    reported = {f.feature for f in run.features}
    missing = [FeatureDrift(feature=e, outcome="missing") for e in expected if e not in reported]
    return run.model_copy(update={"features": run.features + missing})
