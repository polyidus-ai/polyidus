"""Routes back from a drifted column."""

from datetime import timedelta

import pytest

from polyidus.core.system_map import ColumnRef, Dataset, Process, System, SystemMap
from polyidus.core.trace import Route, step_back, trace, upstream


def column(text: str) -> ColumnRef:
    dataset, _, name = text.partition(".")
    return ColumnRef(dataset, name or None)


def make_map(*processes: Process, features: tuple[str, ...] = ()) -> SystemMap:
    names = {n for p in processes for n in (*p.reads, *p.writes)}
    starts = {f: column(f) for f in features}
    return SystemMap(
        {n: Dataset(n) for n in sorted(names)},
        {p.name: p for p in processes},
        {"model": System("model", starts)},
    )


def process(name: str, reads: str, writes: str, derives=None, **days: float) -> Process:
    return Process(
        name,
        reads=tuple(reads.split()),
        writes=tuple(writes.split()),
        covers={k: timedelta(days=v) for k, v in days.items()},
        derives={
            column(k): tuple(column(c) for c in v.split()) for k, v in (derives or {}).items()
        },
    )


@pytest.fixture(scope="module")
def fraud() -> SystemMap:
    """The pipeline used as the example in the system design, in full."""
    offline, online = "user-features-offline", "user-features-online"
    return make_map(
        process("payments-service", "", "transactions"),
        process("cdc", "transactions", "txn-events"),
        process("land-events", "txn-events", "raw-transactions"),
        process(
            "convert-currency",
            "raw-transactions exchange-rates",
            "clean-transactions",
            {
                "clean-transactions.amount_usd": "raw-transactions.amount"
                " raw-transactions.currency exchange-rates.currency exchange-rates.rate"
            },
        ),
        process(
            "build-features",
            "clean-transactions",
            offline,
            {f"{offline}.avg_amount_30d": "clean-transactions.amount_usd"},
            **{"clean-transactions": 30},
        ),
        process(
            "materialize",
            offline,
            online,
            {f"{online}.avg_amount_30d": f"{offline}.avg_amount_30d"},
        ),
        process(
            "stream-features",
            "txn-events",
            online,
            {f"{online}.txn_count_1h": "txn-events.user_id"},
            **{"txn-events": 1 / 24},
        ),
    )


def summary(route: Route) -> dict[str, tuple[tuple[str, ...] | None, int]]:
    """Each dataset's columns, and its reach in days."""
    return {name: (s.columns, s.reach.days) for name, s in route.datasets.items()}


def test_batch_feature(fraud):
    route = trace(fraud, column("user-features-offline.avg_amount_30d"))
    assert list(summary(route).items()) == [
        ("user-features-offline", (("avg_amount_30d",), 0)),
        ("clean-transactions", (("amount_usd",), 30)),
        ("raw-transactions", (("amount", "currency"), 30)),
        ("txn-events", (None, 30)),
        ("transactions", (None, 30)),
        ("exchange-rates", (("currency", "rate"), 30)),
    ]
    assert route.datasets["exchange-rates"].written_by == ()
    assert route.every_input == ("land-events", "cdc")
    assert route.latest_only == ("convert-currency", "land-events", "cdc")


def test_streaming_feature_does_not_visit_other_writers(fraud):
    route = trace(fraud, column("user-features-online.txn_count_1h"))
    assert route.boxes == {
        "user-features-online",
        "stream-features",
        "txn-events",
        "cdc",
        "transactions",
        "payments-service",
    }
    assert route.datasets["transactions"].reach == timedelta(hours=1)


def test_copied_feature_goes_through_the_copy(fraud):
    route = trace(fraud, column("user-features-online.avg_amount_30d"))
    assert "materialize" in route.boxes
    assert "stream-features" not in route.boxes


def test_without_derives_every_input_is_followed():
    route = trace(make_map(process("p", "a b", "out")), column("out.x"))
    assert summary(route) == {"out": (("x",), 0), "a": (None, 0), "b": (None, 0)}
    assert route.every_input == ("p",)


def test_every_writer_is_followed_if_none_lists_the_column():
    system_map = make_map(process("p", "a", "out", {"out.y": "a.y"}), process("q", "b", "out"))
    assert set(trace(system_map, column("out.x")).datasets) == {"out", "a", "b"}
    assert set(trace(system_map, column("out.y")).datasets) == {"out", "a"}


def test_periods_add_up_for_each_input():
    system_map = make_map(
        process("build", "clean", "features", clean=30),
        process("convert", "raw rates", "clean", raw=1),
    )
    route = trace(system_map, column("features.x"))
    assert {n: days for n, (_, days) in summary(route).items()} == {
        "features": 0,
        "clean": 30,
        "raw": 31,
        "rates": 30,
    }
    assert route.latest_only == ("convert",)


def test_process_that_reads_its_own_output():
    system_map = make_map(process("p", "new total", "total", new=1, total=1))
    route = trace(system_map, column("total.x"))
    assert set(route.datasets) == {"total", "new"}
    assert route.datasets["new"].reach <= timedelta(days=2)


def test_loop_through_several_boxes():
    system_map = make_map(
        process("predict", "features", "scores", features=1),
        process("act", "scores", "events", scores=1),
        process("build", "events", "features", events=1),
    )
    route = trace(system_map, column("features.x"))
    assert set(route.datasets) == {"features", "events", "scores"}


def test_column_made_from_another_column_of_the_same_table():
    system_map = make_map(process("p", "t raw", "t", {"t.a": "t.b", "t.b": "raw.c"}, t=2, raw=3))
    assert summary(trace(system_map, column("t.a"))) == {
        "t": (("a", "b"), 2),
        "raw": (("c",), 5),
    }


@pytest.mark.parametrize("order", [1, -1])
def test_two_routes_keep_the_longer_period(order):
    processes = [
        process("join", "short long", "out"),
        process("s", "source", "short", source=1),
        process("l", "source", "long", source=30),
        process("load", "origin", "source", origin=1),
    ]
    route = trace(make_map(*processes[::order]), column("out.x"))
    assert route.datasets["source"].reach == timedelta(days=30)
    assert route.datasets["origin"].reach == timedelta(days=31)


def test_step_back_is_one_step(fraud):
    [hop] = step_back(fraud, column("clean-transactions.amount_usd"))
    assert (hop.process.name, hop.precise) == ("convert-currency", True)
    assert [str(c) for c in hop.inputs] == [
        "raw-transactions.amount",
        "raw-transactions.currency",
        "exchange-rates.currency",
        "exchange-rates.rate",
    ]
    assert step_back(fraud, column("exchange-rates.rate")) == ()


def test_upstream_of_a_model():
    system_map = make_map(process("p", "a", "b"), process("q", "a", "other"), features=("b.x",))
    assert upstream(system_map, "model") == {"a", "p", "b"}


def test_very_long_pipeline():
    chain = [process(f"p{i}", f"d{i + 1}", f"d{i}", **{f"d{i + 1}": 1}) for i in range(3000)]
    system_map = make_map(*chain)
    # 3000 lookups over 3000 processes would be slow, and is not what this tests.
    by_output = {p.writes[0]: (p,) for p in chain}
    object.__setattr__(system_map, "writers", lambda name: by_output.get(name, ()))
    assert trace(system_map, column("d0.x")).datasets["d3000"].reach.days == 3000


def test_many_joins_do_not_multiply_the_work():
    # Two boxes at each of 40 levels: 2**40 routes, but only 80 boxes.
    layers = [
        process(f"p{i}{side}", f"a{i + 1} b{i + 1}", f"{side}{i}", **{f"a{i + 1}": 1})
        for i in range(40)
        for side in "ab"
    ]
    assert trace(make_map(*layers), column("a0.x")).datasets["a40"].reach.days == 40
