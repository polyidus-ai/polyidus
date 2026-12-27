"""The commands, as a user runs them."""

import ast
import shutil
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
