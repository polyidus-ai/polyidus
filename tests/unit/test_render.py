"""How results look as text."""

import re
from datetime import timedelta

import pytest

from polyidus.core.system_map import ColumnRef, Dataset, Process, System, SystemMap
from polyidus.core.trace import trace
from polyidus.render import (
    _duration,
    map_as_mermaid,
    route_as_mermaid,
    route_as_text,
    without_tree_characters,
)


def make_map() -> SystemMap:
    datasets = [Dataset("out"), Dataset("end", external=True), Dataset("mid-dle"), Dataset("top")]
    processes = [
        Process("join", ("mid-dle", "end"), ("out",), {"end": timedelta(days=2)}),
        Process("load", ("end",), ("mid-dle",), {"end": timedelta(hours=1)}),
        Process("copy", ("out",), ("top",)),
    ]
    systems = [
        System("model", {"f": ColumnRef("out", "f")}),
        System("out", {"g": ColumnRef("top", "g")}),
    ]
    return SystemMap(
        {d.name: d for d in datasets},
        {p.name: p for p in processes},
        {s.name: s for s in systems},
    )


def days(**periods: int) -> dict[str, timedelta]:
    return {name: timedelta(days=n) for name, n in periods.items()}


def draw(*processes: Process, details: bool = False, start: str = "out") -> list[str]:
    names = {n for p in processes for n in (*p.reads, *p.writes)}
    external = names - {n for p in processes for n in p.writes}
    system_map = SystemMap(
        {n: Dataset(n, external=n in external) for n in names}, {p.name: p for p in processes}, {}
    )
    route = trace(system_map, ColumnRef(start, "x"))
    title, blank, *lines = route_as_text(route, "my feature", details).splitlines()
    assert (title, blank) == ("my feature", "")
    # Without the padding between columns; the indentation still counts.
    return [re.sub(r"(?<=[^ │]) {3,}", " | ", line) for line in lines]


def test_each_source_is_a_branch_with_its_own_time():
    lines = draw(
        Process("build", ("a", "b"), ("out",), days(a=30, b=1)),
        Process("make-a", ("raw",), ("a",), days(raw=1)),
        Process("make-b", ("raw",), ("b",), days(raw=90)),
    )
    assert lines == [
        "out.x | made by build",
        "├─ a (any column) | 30 days | made by make-a",
        "│  └─ raw (any column) | 31 days | outside source",
        "└─ b (any column) | 1 day | made by make-b",
        "   └─ raw (any column) | 91 days | outside source",
    ]


@pytest.mark.parametrize(("a", "b", "where"), [(1, 90, "below"), (90, 1, "above")])
def test_shared_sources_are_shown_on_the_longest_branch(a, b, where):
    lines = draw(
        Process("build", ("a", "b"), ("out",)),
        Process("make-a", ("shared",), ("a",), days(shared=a)),
        Process("make-b", ("shared",), ("b",), days(shared=b)),
        Process("load", ("raw",), ("shared",)),
    )
    [pointer] = [line for line in lines if "see" in line]
    assert pointer.endswith(f"shared (any column) | 1 day | see shared {where}")
    [raw] = [line for line in lines if "raw" in line]
    assert "90 days" in raw


def test_several_writers():
    assert draw(Process("p", ("a",), ("out",)), Process("q", ("b",), ("out",))) == [
        "out.x | made by p and q",
        "├─ a (any column)  <- p | latest | outside source",
        "└─ b (any column)  <- q | latest | outside source",
    ]


def test_loop():
    assert draw(
        Process("build", ("scores", "raw"), ("out",)), Process("score", ("out",), ("scores",))
    ) == [
        "out.x | made by build",
        "├─ scores (any column) | latest | made by score",
        "│  └─ out (any column) | latest | see out above",
        "└─ raw (any column) | latest | outside source",
    ]


def test_every_dataset_is_explained_once_even_with_loops_between_columns():
    def column(text: str) -> ColumnRef:
        return ColumnRef(*text.split("."))

    def derives(**columns: str):
        return {column(k.replace("_", ".")): (column(v),) for k, v in columns.items()}

    # out.x <- a.x <- b.x <- a.y <- raw.x: "a" and "b" lead to each other, but do not loop.
    lines = draw(
        Process("p", ("a",), ("out",), derives=derives(out_x="a.x")),
        Process("q", ("b", "raw"), ("a",), days(b=1), derives(a_x="b.x", a_y="raw.x")),
        Process("r", ("a",), ("b",), days(a=1), derives(b_x="a.y")),
    )
    assert sum("made by q" in line for line in lines) == 1
    assert sum("made by r" in line for line in lines) == 1
    assert any("raw.x" in line for line in lines)


def test_route_that_stops_without_a_writer():
    system_map = SystemMap({"a": Dataset("a")}, {}, {})
    text = route_as_text(trace(system_map, ColumnRef("a", "x")), "f", details=True)
    assert text.endswith("nothing writes this")


def test_details():
    lines = draw(Process("p", ("a",), ("out",)), details=True)
    assert lines == [
        "out.x [nothing to check] | made by p [nothing to check]",
        "└─ a (any column) [nothing to check] | latest | outside source",
        "",
        "Less certain:",
        '  "derives" does not say what these use, so every input is followed: p.',
        '  "covers" does not say how much these use, so only the latest is assumed: p.',
    ]


def test_very_long_route():
    chain = [Process(f"p{i}", (f"d{i + 1}",), (f"d{i}",)) for i in range(1200)]
    assert len(draw(*chain, start="d0")) == 1201


def test_tree_without_special_characters():
    text = without_tree_characters("├─ a\n│  └─ b\n")
    assert text == "|- a\n|  `- b\n"


def test_route_as_mermaid():
    process = Process("p", ("a", "out"), ("out",), days(a=2))
    system_map = SystemMap(
        {"a": Dataset("a", external=True), "out": Dataset("out")}, {"p": process}, {}
    )
    route = trace(system_map, ColumnRef("out", None))
    lines = route_as_mermaid(route, 'odd "name"\x1b').splitlines()
    assert lines == [
        "flowchart LR",
        '  b_out[("out")]',
        '  b_a[("a")]',
        '  b_p["p"]',
        '  feature(["odd #quot;name#quot;?"])',
        '  b_a -->|"2 days"| b_p',
        '  b_out -.->|"loops back"| b_p',
        "  b_p --> b_out",
        "  b_out --> feature",
        "  classDef external stroke-dasharray: 5 5",
        "  class b_a external",
    ]


@pytest.mark.parametrize(
    ("period", "text"),
    [
        (timedelta(), "latest"),
        (timedelta(minutes=15), "15 minutes"),
        (timedelta(days=31), "31 days"),
        (timedelta(days=30, hours=1, minutes=5), "30 days 1 hour 5 minutes"),
        (timedelta(hours=24), "1 day"),
    ],
)
def test_duration(period, text):
    assert _duration(period) == text


def nodes(text: str) -> list[str]:
    return re.findall(r'^  (\w+)[\[(]+"', text, re.MULTILINE)


def test_whole_map_as_mermaid():
    lines = map_as_mermaid(make_map()).splitlines()
    assert lines[0] == "flowchart LR"
    for expected in [
        '  b_mid_dle[("mid-dle")]',
        '  b_join["join"]',
        '  s_model(["model"])',
        "  b_mid_dle --> b_join",
        "  b_join --> b_out",
        "  b_out --> s_model",
        "  class b_end external",
    ]:
        assert expected in lines


def test_model_and_dataset_with_the_same_name_stay_apart():
    found = nodes(map_as_mermaid(make_map()))
    assert {"b_out", "s_out"} <= set(found)
    assert len(found) == len(set(found)) == 9


def test_one_model_as_mermaid():
    text = map_as_mermaid(make_map(), "model")
    assert set(nodes(text)) == {"b_out", "b_end", "b_mid_dle", "b_join", "b_load", "s_model"}
    assert "copy" not in text
