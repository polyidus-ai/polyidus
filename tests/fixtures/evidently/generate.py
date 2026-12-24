"""Writes real Evidently output for the parser tests. Polyidus itself never imports Evidently.

    uv run --no-project --python 3.12 --with evidently==0.7.23 --with "pandas<3" \
        python tests/fixtures/evidently/generate.py
"""

import json
from pathlib import Path

import evidently
import numpy as np
import pandas as pd
from evidently import Report
from evidently.metrics import ValueDrift
from evidently.presets import DataDriftPreset
from evidently.tests import lt

OUT = Path(__file__).parent / evidently.__version__
rng = np.random.default_rng(0)


def sessions(n: int, factor: float) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "minutes_watched": rng.gamma(2, 25, n) * factor,
            "sessions": rng.poisson(4, n).astype(float),
            "device": rng.choice(["tv", "mobile", "web"], n),
        }
    )


def save(name: str, metrics: list, current: pd.DataFrame, reference: pd.DataFrame, tests=True):
    result = Report(metrics, include_tests=tests).run(current, reference)
    text = json.dumps(json.loads(result.json()), indent=2)
    (OUT / f"{name}.json").write_text(text + "\n", encoding="utf-8")


OUT.mkdir(exist_ok=True)
preset = [DataDriftPreset()]
ref, cur = sessions(3000, 1), sessions(2000, 60)  # minutes stored as seconds
save("distance", preset, cur, ref)
save("no_drift", preset, sessions(2000, 1), ref)
save("no_tests", preset, cur, ref, tests=False)
save("missing_column", preset, cur.drop(columns="device"), ref)
save("p_value", preset, sessions(300, 60), sessions(500, 1))  # small data: p-values
warn = ValueDrift(column="minutes_watched", tests=[lt(0.1, is_critical=False)])
save("warning", [warn], cur, ref)
