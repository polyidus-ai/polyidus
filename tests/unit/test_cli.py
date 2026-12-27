"""The commands, as a user runs them."""

import ast
import io
import shutil
import sys
from pathlib import Path

import pytest

from polyidus import cli

ROOT = Path(__file__).parents[2]
CURRENCY = "pipelines/payments/currency.yaml"


@pytest.fixture
def folder(tmp_path, monkeypatch) -> Path:
    shutil.copytree(ROOT / "examples" / "fraud-config", tmp_path / "config")
    monkeypatch.chdir(tmp_path / "config")
    monkeypatch.setenv("POLYIDUS_FRAUD_TOKEN", "fraud-token")
    monkeypatch.setattr(cli.uvicorn, "run", lambda *_, **__: pytest.fail("started"))
    return tmp_path / "config"


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_c01_c04_validate_the_example(folder, capsys):
    assert cli.main(["validate"]) == 0
    out = capsys.readouterr().out
    assert "WARN   connections.yaml:4  payments-db.tool" in out
    assert f"pipeline     {CURRENCY}       2 datasets, 1 process\n" in out
    assert out.endswith("The configuration is valid. 8 warnings.\n")


def test_c02_validate_shows_the_problem(folder, capsys):
    edit(folder / CURRENCY, "exchange-rates]", "exchange-rate]")
    assert cli.main(["validate", "--config", str(folder / "polyidus.yaml")]) == 1
    out = capsys.readouterr().out
    assert out.startswith(
        f"ERROR  {CURRENCY}:15  convert-currency.reads\n"
        '       Unknown dataset "exchange-rate".\n'
        '       Did you mean "exchange-rates"?\n'
    )
    assert out.endswith("1 error, 8 warnings.\n")


def test_c03_validate_says_what_was_skipped(folder, capsys):
    edit(folder / CURRENCY, "    logs:", "    log:")
    assert cli.main(["validate"]) == 1
    out = capsys.readouterr().out
    assert out.endswith("1 error. Checks between files were skipped; fix this and run again.\n")


def test_c05_serve_refuses_a_bad_config(folder, capsys):
    edit(folder / CURRENCY, "exchange-rates]", "exchange-rate]")
    assert cli.main(["serve"]) == 1
    assert 'Unknown dataset "exchange-rate".' in capsys.readouterr().err
    assert not (folder / "polyidus.db").exists()


def test_c06_serve_needs_its_secrets(folder, capsys, monkeypatch):
    monkeypatch.delenv("POLYIDUS_FRAUD_TOKEN")
    assert cli.main(["serve"]) == 1
    assert "'env:POLYIDUS_FRAUD_TOKEN' is missing or empty" in capsys.readouterr().err


def test_c07_serve_refuses_a_shared_token(folder, capsys):
    edit(
        folder / "polyidus.yaml",
        "submitters:\n",
        'submitters:\n  other-job: { token: "env:POLYIDUS_FRAUD_TOKEN", systems: [fraud] }\n',
    )
    assert cli.main(["serve"]) == 1
    err = capsys.readouterr().err
    assert "'other-job' and 'fraud-drift-job' have the same token" in err
    assert "fraud-token" not in err


def test_serve_starts(folder, monkeypatch):
    started = []
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, **kwargs: started.append(kwargs))
    assert cli.main(["serve", "--port", "9000"]) == 0
    assert started == [{"host": "127.0.0.1", "port": 9000}]
    assert (folder / "polyidus.db").exists()


def test_control_codes_are_not_printed(folder, capsys):
    edit(folder / CURRENCY, "    logs:", '    "lo\\e[31mgs":')
    assert cli.main(["validate"]) == 1
    assert "\x1b" not in capsys.readouterr().out


def test_m06_core_does_not_depend_on_other_packages():
    for file in (ROOT / "src" / "polyidus" / "core").glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            names = [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            names += [a.name for a in node.names] if isinstance(node, ast.Import) else []
            others = [n for n in names if n.startswith("polyidus") and ".core" not in n]
            assert not others, f"{file.name} imports {others}"


# --- graph and trace ---


def test_trace_shows_the_route(folder, capsys):
    assert cli.main(["trace", "fraud", "txn_count_1h"]) == 0
    out, err = capsys.readouterr()
    assert out == (
        "txn_count_1h\n\n"
        "user-features-online.txn_count_1h            made by stream-features\n"
        "└─ txn-events.user_id               1 hour   made by cdc\n"
        "   └─ transactions (any column)     1 hour   made by payments-service\n"
    )
    assert err == ""


def test_trace_details(folder, capsys):
    assert cli.main(["trace", "fraud", "avg_amt", "--details"]) == 0
    out = capsys.readouterr().out
    assert "made by build-features [runs, changes, logs]\n" in out
    assert "every input is followed: land-events, cdc.\n" in out


def test_trace_to_a_file(folder, capsys):
    assert cli.main(["trace", "fraud", "avg_amt", "--output", "route.mmd"]) == 0
    assert capsys.readouterr().out == ""
    assert '-->|"30 days"|' in (folder / "route.mmd").read_text(encoding="utf-8")


def test_trace_on_a_console_without_tree_characters(folder, monkeypatch):
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    assert cli.main(["trace", "fraud", "txn_count_1h"]) == 0
    sys.stdout.flush()
    assert b"`- txn-events.user_id" in raw.getvalue()


@pytest.mark.parametrize(
    ("system", "feature", "message"),
    [
        ("frau", "avg_amt", 'Unknown system "frau". Did you mean "fraud"?'),
        ("zzz", "avg_amt", 'Unknown system "zzz". The systems are: fraud.'),
        (
            "fraud",
            "avg_amount_30d",
            'Unknown feature "avg_amount_30d" of "fraud". The drift tool calls this "avg_amt".',
        ),
        ("fraud", "avg_am", 'Unknown feature "avg_am" of "fraud". Did you mean "avg_amt"?'),
        (
            "fraud",
            "xyz",
            'Unknown feature "xyz" of "fraud". Its features are: avg_amt, txn_count_1h.',
        ),
    ],
)
def test_t08_trace_explains_an_unknown_name(folder, capsys, system, feature, message):
    assert cli.main(["trace", system, feature]) == 1
    out, err = capsys.readouterr()
    assert (out, err) == ("", f"{message}\n")


def test_t09_graph_contains_only_names(folder, capsys):
    assert cli.main(["graph"]) == 0
    out = capsys.readouterr().out
    assert out.count('["') + out.count('("') == 15
    for private in ("internal", "clean.transactions", "polyidus_ro", "SECRET", "TOKEN", "acme"):
        assert private not in out


def test_graph_of_one_model_to_a_file(folder, capsys):
    assert cli.main(["graph", "--system", "fraud", "--output", "map é.mmd"]) == 0
    assert capsys.readouterr().out == ""
    data = (folder / "map é.mmd").read_bytes()
    assert data.startswith(b"flowchart LR\n") and b"\r" not in data


def test_graph_of_an_unknown_model(folder, capsys):
    assert cli.main(["graph", "--system", "frau", "--output", "x.mmd"]) == 1
    assert 'Did you mean "fraud"?' in capsys.readouterr().err
    assert not (folder / "x.mmd").exists()


def test_graph_that_cannot_be_written(folder, capsys):
    assert cli.main(["graph", "--output", "absent/x.mmd"]) == 1
    assert "cannot write" in capsys.readouterr().err


@pytest.mark.parametrize("command", [["graph"], ["trace", "fraud", "avg_amt"]])
def test_graph_and_trace_need_a_valid_config(folder, capsys, command):
    edit(folder / CURRENCY, "exchange-rates]", "exchange-rate]")
    assert cli.main(command) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert 'Unknown dataset "exchange-rate".' in err
