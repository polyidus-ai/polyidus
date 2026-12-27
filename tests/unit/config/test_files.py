"""Step 1: finding files."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from config_helpers import CURRENCY, MAIN, error, warning

from polyidus.config import load
from polyidus.config.problems import Step

EMPTY = "version: 1\n"


def names(result) -> list[str]:
    return [f.name for f in result.files]


def link_folder(link: Path, target: Path) -> None:
    """A link to a folder. Windows allows a junction where it does not allow a symlink."""
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", link, target], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


def link_file(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("this machine does not allow links to files")


def test_f01_no_main_config(fraud):
    result = fraud.load("absent.yaml")
    assert result.problems == [error("absent.yaml", None, "", "File not found.")]
    assert result.failed_step is Step.FIND


@pytest.mark.parametrize(
    ("old", "new", "field", "message"),
    [
        ("[pipelines/]", "[pipeline/]", "pipelines", '"pipeline/" does not exist.'),
        ("[pipelines/]", '["t/*/p/"]', "pipelines", '"t/*/p/" matches nothing.'),
        ("connections: conn", "connections: x", "connections", '"xections.yaml" does not exist.'),
        (
            "connections: connections.yaml",
            "connections: systems",
            "connections",
            '"systems" is a folder. There is exactly one connections file.',
        ),
        ("[systems/]", "[README.md]", "systems", '"README.md" must end in .yaml.'),
    ],
    ids=["F02", "F03", "F04", "connections-folder", "wrong-ending"],
)
def test_bad_paths(fraud, old, new, field, message):
    fraud.write("README.md", "")
    fraud.replace(MAIN, old, new)
    line = fraud.line(MAIN, f"  {field}:")
    assert fraud.new_problems() == [error(MAIN, line, f"paths.{field}", message)]
    assert fraud.load().failed_step is Step.FIND


def test_f05_file_used_as_two_kinds(fraud):
    fraud.replace(MAIN, "[systems/]", "[systems/, pipelines/payments/currency.yaml]")
    [problem] = fraud.new_problems()
    assert problem.where == "paths.systems"
    assert problem.message == (f'"{CURRENCY}" is listed as two kinds of file: pipeline and system.')


def test_f06_connections_inside_pipelines(fraud):
    (fraud.path / "connections.yaml").rename(fraud.path / "pipelines" / "connections.yaml")
    fraud.replace(MAIN, "connections: conn", "connections: pipelines/conn")
    [problem] = fraud.new_problems()
    assert "two kinds of file: connections and pipeline" in problem.message


@pytest.mark.parametrize("listed", ["pipelines/", "pipelines/*/", "pipelines/**/*.yaml"])
def test_f07_link_that_leads_outside(fraud, tmp_path, listed):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.yaml").write_text("private: [")
    link_folder(fraud.path / "pipelines" / "sneaky", outside)
    fraud.replace(MAIN, "[pipelines/]", f'["{listed}"]')
    result = fraud.load()
    assert result.failed_step is Step.FIND
    assert result.problems
    assert all("leads outside its folder" in p.message for p in result.problems)
    assert not any("secret" in n for n in names(result))


def test_f07_link_to_a_file_outside(fraud, tmp_path):
    (tmp_path / "secret.yaml").write_text("private: [")
    link_file(fraud.path / "pipelines" / "sneaky.yaml", tmp_path / "secret.yaml")
    [problem] = fraud.new_problems()
    assert "leads outside its folder" in problem.message


def test_a_link_to_a_parent_does_not_loop(fraud):
    link_folder(fraud.path / "pipelines" / "payments" / "again", fraud.path / "pipelines")
    assert len(fraud.load().files) == 5


def test_f08_deep_folders(fraud):
    fraud.write("pipelines/a/b/c/deep.yaml", EMPTY)
    assert "pipelines/a/b/c/deep.yaml" in names(fraud.load())


def test_f09_matched_twice_is_loaded_once(fraud):
    fraud.replace(MAIN, "[pipelines/]", '[pipelines/, "pipelines/*/", pipelines/payments]')
    assert fraud.new_problems() == []
    assert len(fraud.load().files) == 5


@pytest.mark.parametrize(
    "pattern", ["**/drafts/**", "pipelines/drafts/", "pipelines/drafts", "**/bro*.yaml"]
)
def test_f10_exclude(fraud, pattern):
    fraud.write("pipelines/drafts/broken.yaml", "x: [")
    assert fraud.load().config is None
    fraud.replace(MAIN, "[systems/]", f'[systems/]\n  exclude: ["{pattern}"]')
    assert fraud.new_problems() == []


def test_exclude_star_stays_within_one_name(fraud):
    fraud.write("pipelines/drafts/broken.yaml", "x: [")
    fraud.replace(MAIN, "[systems/]", '[systems/]\n  exclude: ["pipelines/*.yaml"]')
    assert fraud.load().failed_step is Step.READ


def test_f11_hidden_files_and_folders(fraud):
    fraud.write("pipelines/.hidden.yaml", "x: [")
    fraud.write("pipelines/.git/config.yaml", "x: [")
    assert fraud.new_problems() == []


def test_f12_yml_is_not_loaded(fraud):
    fraud.write("pipelines/extra.yml", "x: [")
    assert fraud.new_problems() == [
        warning(
            MAIN,
            fraud.line(MAIN, "pipelines:"),
            "paths.pipelines",
            '"pipelines/extra.yml" is not loaded.',
            "Rename it to end in .yaml.",
        )
    ]


def test_f13_folder_without_config_files(fraud):
    (fraud.path / "empty").mkdir()
    fraud.replace(MAIN, "[pipelines/]", "[pipelines/, empty/]")
    assert [p.message for p in fraud.new_problems()] == ['"empty" contains no config files.']


def test_f14_running_from_another_folder(fraud, tmp_path, monkeypatch):
    expected = fraud.load()
    monkeypatch.chdir(tmp_path)
    result = load(Path("config") / MAIN)
    assert result == expected
    assert result.config and result.config.database == fraud.path / "polyidus.db"
    monkeypatch.chdir(fraud.path)
    assert load(Path(MAIN)) == expected


def test_f15_link_inside_its_folder(fraud):
    link_folder(fraud.path / "pipelines" / "same", fraud.path / "pipelines" / "payments")
    assert fraud.new_problems() == []
    assert len(fraud.load().files) == 5


def test_f16_team_layout(fraud):
    for team in ("payments", "features"):
        target = fraud.path / "teams" / team / "pipelines"
        target.parent.mkdir(parents=True)
        os.rename(fraud.path / "pipelines" / team, target)
    fraud.replace(MAIN, "[pipelines/]", '["teams/*/pipelines/"]')
    assert fraud.new_problems() == []
    assert "teams/payments/pipelines/currency.yaml" in names(fraud.load())
