"""Turns a valid request into a DriftRun, using the parser for its tool."""

from collections.abc import Iterable

from polyidus.core.drift import DriftRun, FeatureDrift

from .parsers import PARSERS
from .schemas import DriftRunRequest


def to_drift_run(req: DriftRunRequest, expected: Iterable[str] = ()) -> DriftRun:
    """``expected`` features that the tool did not report are added as "missing"."""
    features = PARSERS[req.tool].parse(req.result, req.tool_version)
    reported = {f.feature for f in features}
    missing = [FeatureDrift(feature=e, outcome="missing") for e in expected if e not in reported]
    return DriftRun(
        run_id=req.run_id,
        system=req.system,
        tool=req.tool,
        finished_at=req.finished_at,
        current=req.current,
        reference=req.reference,
        features=features + missing,
        report_url=str(req.report_url) if req.report_url else None,
    )
