from datetime import UTC, datetime, timedelta

import pytest

from polyidus.core.drift import DataWindow, DriftRun, FeatureDrift, Tool
from polyidus.triggers.decision import Plan, decide, is_outdated

END = datetime(2027, 1, 12, tzinfo=UTC)


def run(**outcomes) -> DriftRun:
    window = DataWindow(start=END - timedelta(days=7), end=END)
    return DriftRun(
        run_id="r",
        system="churn",
        tool=Tool.CUSTOM,
        finished_at=END,
        current=window,
        reference=window,
        features=[FeatureDrift(feature=k, outcome=v) for k, v in outcomes.items()],
    )


@pytest.mark.parametrize(
    ("outcomes", "open_incidents", "expected"),
    [
        ({"a": "ok"}, {}, Plan("no_drift")),
        ({"a": "warning"}, {}, Plan("no_drift")),
        ({"a": "unknown", "b": "ok"}, {}, Plan("undetermined")),
        ({"a": "drifted"}, {}, Plan("investigating", new=["a"])),
        ({"a": "missing"}, {}, Plan("investigating", new=["a"])),
        ({"a": "drifted"}, {"a": 1}, Plan("attached", linked={"a": 1})),
        ({"a": "missing"}, {"a": 1}, Plan("attached", linked={"a": 1})),
        ({"a": "ok"}, {"a": 1}, Plan("no_drift", recovered=["a"])),
        # Neither of these proves that the feature recovered.
        ({"a": "warning"}, {"a": 1}, Plan("no_drift")),
        ({"a": "unknown"}, {"a": 1}, Plan("undetermined")),
        # A problem matters more than an unknown.
        ({"a": "unknown", "b": "drifted"}, {}, Plan("investigating", new=["b"])),
        ({"a": "ok", "b": "drifted"}, {"a": 1}, Plan("investigating", new=["b"], recovered=["a"])),
    ],
)
def test_decide(outcomes, open_incidents, expected):
    assert decide(run(**outcomes), open_incidents) == expected


def test_new_features_share_one_incident_and_others_keep_their_own():
    names = ["minutes_watched", "sessions", "device", "titles_watched", "plan"]
    plan = decide(run(**dict.fromkeys(names, "drifted")), {"minutes_watched": 1, "sessions": 2})
    assert plan == Plan(
        "investigating",
        linked={"minutes_watched": 1, "sessions": 2},
        new=["device", "titles_watched", "plan"],
    )


def test_is_outdated():
    assert not is_outdated(run(), None)
    assert not is_outdated(run(), END)  # the same period again, such as a corrected run
    assert is_outdated(run(), END + timedelta(seconds=1))
