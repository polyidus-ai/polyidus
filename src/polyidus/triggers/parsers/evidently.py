"""Parser for ``tool: "evidently"``: the unmodified output of Evidently's ``.json()``.

Checked against real output of 0.7.23 (tests/fixtures/evidently). Scores live in
``metrics`` and verdicts in ``tests``; a test points at its metric by ID.
"""

import math
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from polyidus.core.drift import FeatureDrift, Outcome

from .base import ParseError

VALUE_DRIFT = "evidently:metric_v2:ValueDrift"

OUTCOMES: dict[str, Outcome] = {"FAIL": "drifted", "SUCCESS": "ok", "WARNING": "warning"}

# Most serious first: used when one column is measured more than once.
SEVERITY: tuple[Outcome, ...] = ("drifted", "unknown", "warning", "ok")


# Only the fields we need. Everything else in Evidently's output is ignored.
class _Metric(BaseModel):
    id: str
    config: dict[str, Any]
    value: Any = None


class _MetricRef(BaseModel):
    metric_id: str


class _Test(BaseModel):
    metric_config: _MetricRef
    status: str


class _Result(BaseModel):
    metrics: list[_Metric]
    tests: list[_Test]


class _DriftConfig(BaseModel):
    column: str = Field(min_length=1)
    method: str | None = None
    threshold: float | None = None


class EvidentlyParser:
    def parse(self, result: dict[str, Any], tool_version: str | None) -> list[FeatureDrift]:
        if not tool_version:
            raise ParseError("tool_version", "required when tool is 'evidently'")
        try:
            parsed = _Result.model_validate(result)
        except ValidationError as e:
            raise ParseError.from_validation(e, "result") from e

        drift_metrics = [
            (i, m) for i, m in enumerate(parsed.metrics) if m.config.get("type") == VALUE_DRIFT
        ]
        if not drift_metrics:
            # An empty list would look like "no drift" when nothing was checked.
            raise ParseError("result.metrics", "no per-column drift results (ValueDrift) found")
        if not parsed.tests:
            raise ParseError(
                "result.tests", "empty; create the Evidently report with include_tests=True"
            )

        outcomes: dict[str, Outcome] = {}
        for test in parsed.tests:
            metric_id = test.metric_config.metric_id
            outcome = OUTCOMES.get(test.status, "unknown")
            outcomes[metric_id] = _worst(outcome, outcomes.get(metric_id, outcome))

        features: dict[str, FeatureDrift] = {}
        for i, metric in drift_metrics:
            drift = self._feature(i, metric, outcomes.get(metric.id, "unknown"))
            other = features.get(drift.feature)
            if other is None or _worst(drift.outcome, other.outcome) != other.outcome:
                features[drift.feature] = drift
        return list(features.values())

    @staticmethod
    def _feature(index: int, metric: _Metric, outcome: Outcome) -> FeatureDrift:
        try:
            config = _DriftConfig.model_validate(metric.config)
        except ValidationError as e:
            raise ParseError.from_validation(e, f"result.metrics[{index}].config") from e
        return FeatureDrift(
            feature=config.column,
            # The verdict comes from Evidently's test, never from comparing score with
            # threshold: high means drift for distances, low means drift for p-values.
            outcome=outcome,
            method=config.method,
            score=_number(metric.value),
            threshold=_number(config.threshold),
        )


def _worst(a: Outcome, b: Outcome) -> Outcome:
    return a if SEVERITY.index(a) <= SEVERITY.index(b) else b


def _number(value: Any) -> float | None:
    """The score is for display, so an unusable one (such as NaN) is dropped."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)
