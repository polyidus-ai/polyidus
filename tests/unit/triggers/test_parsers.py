import copy
import json
from pathlib import Path

import pytest

from polyidus.core.drift import Tool
from polyidus.triggers.parsers import PARSERS, ParseError

FIXTURES = Path(__file__).parents[2] / "fixtures" / "evidently" / "0.7.23"


def load(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def evidently(result: dict, version: str | None = "0.7.23"):
    return {f.feature: f for f in PARSERS[Tool.EVIDENTLY].parse(result, version)}


def custom(*features: dict):
    return PARSERS[Tool.CUSTOM].parse({"features": list(features)}, None)


def test_every_tool_has_a_parser():
    assert set(PARSERS) == set(Tool)


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        ("distance", {"minutes_watched": "drifted", "sessions": "ok", "device": "ok"}),
        ("p_value", {"minutes_watched": "drifted", "sessions": "ok", "device": "ok"}),
        ("no_drift", {"minutes_watched": "ok", "sessions": "ok", "device": "ok"}),
        ("missing_column", {"minutes_watched": "drifted", "sessions": "ok"}),
        ("warning", {"minutes_watched": "warning"}),
    ],
)
def test_evidently_real_output(fixture, expected):
    assert {k: f.outcome for k, f in evidently(load(fixture)).items()} == expected


def test_evidently_keeps_details_and_ignores_score_direction():
    distance = evidently(load("distance"))["minutes_watched"]
    assert distance.method == "Wasserstein distance (normed)"
    assert distance.score is not None and distance.threshold is not None
    assert distance.score > distance.threshold
    # Also drifted, although the score is far below the threshold.
    p_value = evidently(load("p_value"))["minutes_watched"]
    assert p_value.score is not None and p_value.threshold is not None
    assert p_value.score < p_value.threshold


def test_evidently_without_tests_names_the_setting():
    with pytest.raises(ParseError, match="include_tests=True") as e:
        evidently(load("no_tests"))
    assert e.value.path == "result.tests"


def test_evidently_one_missing_test_affects_only_that_column():
    result = load("distance")
    result["tests"] = [t for t in result["tests"] if "sessions" not in t["name"]]
    outcomes = {k: f.outcome for k, f in evidently(result).items()}
    assert outcomes == {"minutes_watched": "drifted", "sessions": "unknown", "device": "ok"}


def test_evidently_unrecognized_status_is_unknown():
    result = load("warning")
    result["tests"][0]["status"] = "ERROR"
    assert evidently(result)["minutes_watched"].outcome == "unknown"


@pytest.mark.parametrize("reverse", [False, True])
def test_evidently_repeated_column_keeps_most_serious(reverse):
    result = load("no_drift")
    for key in ("metrics", "tests"):
        for item in copy.deepcopy(load("distance")[key]):
            if key == "metrics":
                item["id"] += "-b"
            else:
                item["metric_config"]["metric_id"] += "-b"
            result[key].append(item)
        if reverse:
            result[key].reverse()
    assert evidently(result)["minutes_watched"].outcome == "drifted"


def test_evidently_unusable_score_is_dropped_but_verdict_kept():
    result = load("distance")
    result["metrics"][1]["value"] = float("nan")
    drift = evidently(result)["minutes_watched"]
    assert (drift.outcome, drift.score) == ("drifted", None)


def _without_column(result: dict) -> dict:
    del result["metrics"][1]["config"]["column"]
    return result


@pytest.mark.parametrize(
    ("result", "path"),
    [
        ({}, "result.metrics"),
        ({"metrics": [], "tests": []}, "result.metrics"),
        ({"metrics": [{"config": {}}], "tests": []}, "result.metrics[0].id"),
        ({"metrics": load("distance")["metrics"][:1], "tests": []}, "result.metrics"),
        (_without_column(load("distance")), "result.metrics[1].config.column"),
    ],
)
def test_evidently_rejects_unusable_results(result, path):
    with pytest.raises(ParseError) as e:
        evidently(result)
    assert e.value.path == path


def test_evidently_needs_tool_version():
    with pytest.raises(ParseError) as e:
        evidently(load("distance"), version=None)
    assert e.value.path == "tool_version"


def test_custom():
    a, b = custom(
        {"feature": "a", "drifted": True, "method": "psi", "score": 0.1, "threshold": 0.2},
        {"feature": "b", "drifted": False},
    )
    assert (a.outcome, a.method, a.score, a.threshold) == ("drifted", "psi", 0.1, 0.2)
    assert (b.outcome, b.score) == ("ok", None)


@pytest.mark.parametrize(
    ("features", "path"),
    [
        ([], "result.features"),
        ([{"feature": "a"}], "result.features[0].drifted"),
        ([{"feature": "a", "drifted": "yes"}], "result.features[0].drifted"),
        ([{"feature": "", "drifted": True}], "result.features[0].feature"),
        ([{"feature": "a", "drifted": True, "scor": 1}], "result.features[0].scor"),
        ([{"feature": "a", "drifted": True}] * 2, "result.features[1].feature"),
    ],
)
def test_custom_rejects(features, path):
    with pytest.raises(ParseError) as e:
        custom(*features)
    assert e.value.path == path
