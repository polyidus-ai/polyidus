"""The commands, as a user runs them, and which parts may depend on which."""

import ast
import shutil
from pathlib import Path

import pytest

from polyidus import cli

ROOT = Path(__file__).parents[2]


@pytest.fixture
def folder(tmp_path, monkeypatch) -> Path:
    shutil.copy(ROOT / "examples" / "drift-run" / "polyidus.yaml", tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POLYIDUS_CHURN_TOKEN", "churn-token")
    monkeypatch.setattr(cli.uvicorn, "run", lambda *_, **__: pytest.fail("started"))
    return tmp_path


def test_serve_starts_with_the_example(folder, monkeypatch):
    started = []
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, **kwargs: started.append(kwargs))
    assert cli.main(["serve", "--port", "9000"]) == 0
    assert started == [{"host": "127.0.0.1", "port": 9000}]
    assert (folder / "polyidus.db").exists()


def test_serve_needs_valid_settings(folder, capsys):
    assert cli.main(["serve", "--settings", "absent.yaml"]) == 1
    assert "cannot start: cannot open absent.yaml" in capsys.readouterr().err


def test_serve_needs_the_token(folder, capsys, monkeypatch):
    monkeypatch.delenv("POLYIDUS_CHURN_TOKEN")
    assert cli.main(["serve"]) == 1
    assert "'env:POLYIDUS_CHURN_TOKEN' is missing or empty" in capsys.readouterr().err


def test_serve_needs_a_usable_database(folder, capsys):
    (folder / "polyidus.db").write_text("not a database, but long enough to be read as one" * 9)
    assert cli.main(["serve"]) == 1
    assert "cannot open the database" in capsys.readouterr().err


def test_core_does_not_depend_on_other_packages():
    for file in (ROOT / "src" / "polyidus" / "core").glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            names = [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            names += [a.name for a in node.names] if isinstance(node, ast.Import) else []
            others = [n for n in names if n.startswith("polyidus") and ".core" not in n]
            assert not others, f"{file.name} imports {others}"
