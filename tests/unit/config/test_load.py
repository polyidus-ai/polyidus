"""Configs that load. The IDs are those in the test case document."""

import shutil
from dataclasses import replace
from datetime import timedelta

import pytest
from config_helpers import CONNECTIONS, CURRENCY, FEATURES, FRAUD, INGESTION, MAIN, warning

from polyidus.config import load
from polyidus.config.problems import Severity
from polyidus.config.tools import TOOLS
from polyidus.core.system_map import ColumnRef


def test_l01_example_loads(fraud):
    result = fraud.load()
    assert result.config and result.failed_step is None
    system_map = result.config.map
    sizes = [len(system_map.datasets), len(system_map.processes), len(system_map.systems)]
    assert sizes == [7, 7, 1]
    assert len(result.config.connections) == 8
    assert [(f.name, dict(f.contains)) for f in result.files] == [
        (CONNECTIONS, {"connections": 8}),
        (FEATURES, {"datasets": 2, "processes": 3}),
        (CURRENCY, {"datasets": 2, "processes": 1}),
        (INGESTION, {"datasets": 3, "processes": 3}),
        (FRAUD, {"systems": 1}),
    ]


def test_l01_map_contents(fraud):
    system_map = fraud.load().config.map
    build = system_map.processes["build-features"]
    assert build.reads == ("clean-transactions",)
    assert build.covers == {"clean-transactions": timedelta(days=30)}
    assert build.derives == {
        ColumnRef("user-features-offline", "avg_amount_30d"): (
            ColumnRef("clean-transactions", "amount_usd"),
        )
    }
    assert system_map.datasets["exchange-rates"].external
    assert system_map.datasets["clean-transactions"].data.fields == {
        "table": "clean.transactions",
        "time_column": "created_at",
    }
    writers = system_map.writers("user-features-online")
    assert [p.name for p in writers] == ["materialize", "stream-features"]


def test_l02_one_connector_warning_per_connection(fraud):
    problems = fraud.load().problems
    assert [p.line for p in problems] == [4, 13, 26, 31, 36, 42, 46, 55]
    assert problems[0] == warning(
        CONNECTIONS,
        4,
        "payments-db.tool",
        'Polyidus cannot connect to "postgres" yet.',
        "Boxes that use this connection will be reported as not checked.",
    )


def test_l03_secrets_are_not_read(fraud, monkeypatch):
    monkeypatch.delenv("POLYIDUS_FRAUD_TOKEN", raising=False)
    assert fraud.load().config


def test_l04_no_problems_once_every_tool_is_built(fraud, monkeypatch):
    for name, tool in TOOLS.items():
        built = replace(tool, connector_built=True, auth_built=tool.auth)
        monkeypatch.setitem(TOOLS, name, built)
    assert fraud.load().problems == []


def test_l05_smallest_config(fraud):
    fraud.write(
        "small/polyidus.yaml",
        """version: 1
paths: { connections: connections.yaml, pipelines: [pipeline.yaml], systems: [system.yaml] }
submitters:
  job: { token: "env:T", systems: [s] }
""",
    )
    fraud.write("small/connections.yaml", "version: 1\nconnections: {}\n")
    fraud.write(
        "small/pipeline.yaml",
        """version: 1
datasets:
  source: { external: true }
  features: {}
processes:
  build: { reads: [source], writes: [features] }
""",
    )
    fraud.write(
        "small/system.yaml",
        "version: 1\nsystems:\n  s:\n    features:\n      - { from: features, columns: [f] }\n",
    )
    result = fraud.load("small/polyidus.yaml")
    assert result.config
    assert [(p.severity, p.where) for p in result.problems] == [
        (Severity.WARNING, "source"),
        (Severity.WARNING, "features"),
        (Severity.WARNING, "build"),
        (Severity.WARNING, "s"),
    ]


def test_l06_loading_twice_gives_equal_results(fraud):
    assert fraud.load() == fraud.load()


def test_l07_moving_a_box_keeps_the_map(fraud):
    before = fraud.load().config
    block = fraud.remove_block(CURRENCY, "convert-currency")
    fraud.replace(CURRENCY, "processes:\n", "")
    fraud.write(FEATURES, fraud.read(FEATURES) + block)
    after = fraud.load().config
    assert after.map == before.map
    assert after.fingerprint != before.fingerprint


def test_l08_fingerprint_does_not_depend_on_the_folder(fraud, tmp_path):
    before = fraud.load().config.fingerprint
    shutil.copytree(fraud.path, tmp_path / "elsewhere")
    copy = load(tmp_path / "elsewhere" / MAIN).config
    assert copy and copy.fingerprint == before


@pytest.mark.parametrize("file", [MAIN, CONNECTIONS, INGESTION, FRAUD])
def test_l09_fingerprint_changes_with_any_file(fraud, file):
    before = fraud.load().config.fingerprint
    fraud.write(file, fraud.read(file) + "# comment\n")
    assert fraud.load().config.fingerprint != before


def test_l10_excluded_files_do_not_change_the_fingerprint(fraud):
    fraud.replace(MAIN, "systems/]", 'systems/]\n  exclude: ["**/drafts/**"]')
    before = fraud.load().config.fingerprint
    fraud.write("pipelines/drafts/new.yaml", "not even valid: [")
    assert fraud.load().config.fingerprint == before


def test_line_endings_do_not_change_the_fingerprint(fraud):
    path = fraud.path / CURRENCY
    text = path.read_bytes().replace(b"\r\n", b"\n")
    path.write_bytes(text)
    before = fraud.load().config.fingerprint
    path.write_bytes(text.replace(b"\n", b"\r\n"))
    assert fraud.load().config.fingerprint == before


def test_x39_rename_gives_the_start(fraud):
    system_map = fraud.load().config.map
    assert system_map.expected_features("fraud") == ("avg_amt", "txn_count_1h")
    assert str(system_map.start("fraud", "avg_amt")) == "user-features-offline.avg_amount_30d"
    assert system_map.start("fraud", "never_listed") is None


def test_the_map_cannot_be_changed(fraud):
    system_map = fraud.load().config.map
    with pytest.raises(TypeError):
        system_map.datasets["new"] = None
