"""Step 2: reading YAML."""

import time

import pytest
from config_helpers import CURRENCY, FEATURES, error

from polyidus.config.problems import Step


def test_r01_invalid_yaml(fraud):
    fraud.write(CURRENCY, "version: 1\ndatasets:\n  a: { external: true\n")
    [problem] = fraud.new_problems()
    assert (problem.file, problem.line) == (CURRENCY, 4)
    assert problem.message.startswith("The YAML is not valid")
    assert fraud.load().failed_step is Step.READ


def test_r02_tab(fraud):
    fraud.write(CURRENCY, "version: 1\ndatasets:\n\ta: {}\n")
    assert fraud.new_problems() == [
        error(CURRENCY, 3, "", "Tabs cannot be used for indentation.", "Use spaces.")
    ]


def test_r03_repeated_key(fraud):
    block = fraud.remove_block(CURRENCY, "convert-currency")
    fraud.write(CURRENCY, fraud.read(CURRENCY) + block + block)
    first = fraud.line(CURRENCY, "  convert-currency:")
    assert fraud.new_problems() == [
        error(
            CURRENCY,
            first + len(block.splitlines()),
            "convert-currency",
            '"convert-currency" is written twice.',
            f"It is already on line {first}.",
        )
    ]


@pytest.mark.parametrize(
    ("text", "line"),
    [("version: 1\na: &x [1]\nb: *x\n", 2), ("version: &v 1\n", 1), ("a: *missing\n", 1)],
)
def test_r04_anchors_and_aliases(fraud, text, line):
    fraud.write(CURRENCY, text)
    [problem] = fraud.new_problems()
    assert problem.line == line
    assert problem.message == "YAML anchors (&) and aliases (*) are not allowed."


def test_r05_aliases_that_would_fill_the_memory(fraud):
    lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x, x]"]
    lines += [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 10)}]" for i in range(1, 10)]
    fraud.write(CURRENCY, "\n".join(lines))
    start = time.perf_counter()
    [problem] = fraud.new_problems()
    assert "not allowed" in problem.message
    assert time.perf_counter() - start < 2


@pytest.mark.parametrize(
    "value",
    [
        "!!python/object/apply:os.mkdir [created]",
        "!!python/name:os.system x",
        "!custom x",
        "2026-13-45",
    ],
)
def test_r06_unusual_values(fraud, monkeypatch, value):
    monkeypatch.chdir(fraud.path)
    fraud.write(CURRENCY, f"version: 1\ndatasets: {value}\n")
    [problem] = fraud.new_problems()
    assert problem.line == 2
    assert not (fraud.path / "created").exists()


def test_r07_file_over_1_mb(fraud):
    fraud.write(CURRENCY, "x: [\n" + "#" * 1024 * 1024)
    [problem] = fraud.new_problems()
    assert problem.message == "The file is larger than 1 MB."


def test_r08_not_utf8(fraud):
    (fraud.path / CURRENCY).write_bytes(b"version: 1 # \xff\xfe")
    [problem] = fraud.new_problems()
    assert problem.message == "The file is not UTF-8 text."


def test_utf8_with_a_byte_order_mark(fraud):
    path = fraud.path / CURRENCY
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert fraud.new_problems() == []


def test_r09_two_documents(fraud):
    fraud.write(CURRENCY, "version: 1\n---\nversion: 1\n")
    [problem] = fraud.new_problems()
    assert problem.message == "The file contains more than one YAML document."


def test_r10_every_broken_file_is_reported(fraud):
    fraud.write(CURRENCY, "a: [")
    fraud.write(FEATURES, "a: [")
    assert [p.file for p in fraud.new_problems()] == [FEATURES, CURRENCY]


def test_very_deep_nesting(fraud):
    fraud.write(CURRENCY, "a: " + "[" * 50_000)
    [problem] = fraud.new_problems()
    assert problem.message == "The file is nested too deeply."


def test_unquoted_star(fraud):
    fraud.write(CURRENCY, "a: [*, b]\n")
    [problem] = fraud.new_problems()
    assert problem.line == 1
    assert "quotes" in f"{problem.message} {problem.hint}"


def test_name_that_is_not_text(fraud):
    fraud.write(CURRENCY, "version: 1\ndatasets:\n  no: {}\n")
    assert fraud.new_problems() == [
        error(CURRENCY, 3, "", "Names and fields must be text.", "Add quotes around it.")
    ]
