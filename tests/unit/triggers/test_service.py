import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from polyidus.store.sqlite import SqliteStore, Transaction
from polyidus.triggers.schemas import DriftRunRequest
from polyidus.triggers.service import DriftRunService


class Harness:
    def __init__(self, path):
        self.path = path
        self.service = DriftRunService(SqliteStore(path))

    def submit(self, run_id: str, day: int, system: str = "churn", **drifted: bool):
        """A run whose data ends on ``day`` January."""
        return self.service.submit(
            DriftRunRequest.model_validate(
                {
                    "schema_version": "1",
                    "run_id": run_id,
                    "system": system,
                    "tool": "custom",
                    "finished_at": f"2027-01-{day:02}T02:00:00Z",
                    "current": {
                        "start": "2027-01-01T00:00:00Z",
                        "end": f"2027-01-{day:02}T00:00:00Z",
                    },
                    "reference": {"start": "2026-12-01T00:00:00Z", "end": "2027-01-01T00:00:00Z"},
                    "result": {
                        "features": [{"feature": k, "drifted": v} for k, v in drifted.items()]
                    },
                }
            )
        )

    def decide(self, *args, **kwargs):
        """The decision, and each linked feature's incident."""
        response = self.submit(*args, **kwargs).response
        return response.decision, {
            f.feature: f.incident_id for f in response.features if f.incident_id
        }

    def query(self, sql: str) -> list[tuple]:
        db = sqlite3.connect(self.path)
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()

    def open_incidents(self) -> list[int]:
        return [i for (i,) in self.query("SELECT id FROM incidents WHERE closed_at IS NULL")]


@pytest.fixture
def h(tmp_path) -> Harness:
    return Harness(tmp_path / "test.db")


def test_five_nights(h):
    assert h.decide("mon", 11, minutes=False) == ("no_drift", {})
    assert h.decide("tue", 12, minutes=True) == ("investigating", {"minutes": 1})
    assert h.decide("wed", 13, minutes=True) == ("attached", {"minutes": 1})
    assert h.open_incidents() == [1]
    assert h.decide("thu", 14, minutes=False) == ("no_drift", {})
    assert h.open_incidents() == []
    assert h.decide("fri", 15, minutes=True) == ("investigating", {"minutes": 2})
    assert h.open_incidents() == [2]
    assert h.query("SELECT count(*) FROM drift_runs") == [(5,)]


def test_one_run_can_link_to_three_incidents(h):
    h.submit("a", 11, minutes=True)
    h.submit("b", 12, minutes=True, sessions=True)
    decision, incidents = h.decide(
        "c", 13, minutes=True, sessions=True, device=True, titles=True, plan=True
    )
    assert decision == "investigating"
    assert incidents == {"minutes": 1, "sessions": 2, "device": 3, "titles": 3, "plan": 3}


def test_incident_closes_only_when_all_its_features_recover(h):
    h.submit("a", 11, minutes=True, sessions=True)
    h.submit("b", 12, minutes=False, sessions=True)
    assert h.open_incidents() == [1]
    h.submit("c", 13, minutes=False, sessions=False)
    assert h.open_incidents() == []


def test_recovered_feature_can_drift_again_while_its_incident_is_open(h):
    h.submit("a", 11, minutes=True, sessions=True)
    h.submit("b", 12, minutes=False, sessions=True)
    assert h.decide("c", 13, minutes=True, sessions=True) == (
        "investigating",
        {"minutes": 2, "sessions": 1},
    )


def test_systems_do_not_share_incidents(h):
    h.submit("a", 11, minutes=True)
    assert h.decide("a", 11, system="fraud", minutes=True) == ("investigating", {"minutes": 2})
    h.submit("b", 12, minutes=False)
    assert h.open_incidents() == [2]


def test_exact_retry_is_not_logged_again(h):
    first = h.submit("a", 11, minutes=True)
    h.submit("b", 12, minutes=False)  # even after the incident has closed
    retry = h.submit("a", 11, minutes=True)
    assert retry.duplicate and not first.duplicate
    assert retry.response == first.response
    assert h.query("SELECT count(*) FROM drift_runs") == [(2,)]


def test_corrected_run_is_a_new_revision_and_can_close_the_incident(h):
    h.submit("a", 11, minutes=True)
    corrected = h.submit("a", 11, minutes=False)
    assert (corrected.response.revision, corrected.duplicate) == (2, False)
    assert h.open_incidents() == []
    assert h.query("SELECT revision, decision FROM drift_runs ORDER BY id") == [
        (1, "investigating"),
        (2, "no_drift"),
    ]


def test_outdated_run_is_logged_but_changes_nothing(h):
    h.submit("new", 12, minutes=True, sessions=False)
    assert h.decide("old", 5, minutes=False, sessions=True) == ("outdated", {})
    assert h.open_incidents() == [1]
    assert h.query("SELECT count(*) FROM incidents") == [(1,)]
    assert h.query("SELECT count(*) FROM drift_runs") == [(2,)]


def test_feature_gone_since_the_previous_run_is_missing(h):
    h.submit("a", 11, minutes=False, device=False)
    assert h.decide("b", 12, minutes=False) == ("investigating", {"device": 1})
    assert h.query(
        "SELECT outcome FROM drift_run_features WHERE drift_run_id = 2 ORDER BY rowid"
    ) == [
        ("ok",),
        ("missing",),
    ]
    # It stays missing, with no second incident, until it is reported again.
    assert h.decide("c", 13, minutes=False) == ("attached", {"device": 1})
    assert h.decide("d", 14, minutes=False, device=False) == ("no_drift", {})
    assert h.open_incidents() == []


def test_first_run_and_new_features_have_nothing_missing(h):
    assert h.decide("a", 11, minutes=False) == ("no_drift", {})
    assert h.decide("b", 12, minutes=False, device=False) == ("no_drift", {})


def test_correction_is_not_compared_with_the_run_it_corrects(h):
    h.submit("a", 11, minutes=False)
    h.submit("b", 12, minutes=False, tset=False)  # a wrong name, then corrected
    assert h.decide("b", 12, minutes=False, test=False) == ("no_drift", {})


def test_outdated_run_is_not_what_the_next_run_is_compared_with(h):
    h.submit("a", 12, minutes=False)
    h.submit("old", 5, minutes=False, removed_long_ago=False)
    assert h.decide("b", 13, minutes=False) == ("no_drift", {})


def test_missing_features_of_another_system_are_ignored(h):
    h.submit("a", 11, system="fraud", amount=False)
    assert h.decide("b", 12, minutes=False) == ("no_drift", {})


def test_runs_arriving_together_create_one_incident(h):
    count = 8
    barrier = Barrier(count)

    def submit(i: int) -> str:
        barrier.wait()
        return h.submit(f"run-{i}", 11, minutes=True).response.decision

    with ThreadPoolExecutor(count) as pool:
        decisions = sorted(pool.map(submit, range(count)))
    assert decisions == ["attached"] * (count - 1) + ["investigating"]
    assert h.query("SELECT count(*) FROM incidents") == [(1,)]


def test_failure_halfway_saves_nothing_and_a_retry_works(h, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(Transaction, "save_features", lambda *_: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            h.submit("a", 11, minutes=True)
    assert h.query("SELECT count(*) FROM drift_runs") == [(0,)]
    assert h.query("SELECT count(*) FROM incidents") == [(0,)]
    assert h.decide("a", 11, minutes=True) == ("investigating", {"minutes": 1})
