import sqlite3
from datetime import UTC, datetime

import pytest

from polyidus.core.drift import DataWindow, DriftRun, FeatureDrift, Tool
from polyidus.store import sqlite
from polyidus.store.sqlite import SqliteStore, StoreUnavailable, Transaction

WINDOW = DataWindow(start=datetime(2027, 1, 1, tzinfo=UTC), end=datetime(2027, 1, 8, tzinfo=UTC))
FEATURE = FeatureDrift(feature="a", outcome="drifted", method="psi", score=4.1, threshold=0.2)
RUN = DriftRun(
    run_id="r",
    system="churn",
    tool=Tool.CUSTOM,
    finished_at=WINDOW.end,
    current=WINDOW,
    reference=WINDOW,
    features=[FEATURE],
)


def save(tx: Transaction) -> int:
    return tx.save_run(RUN, 1, "hash", "investigating", "{}")


def test_saved_run_survives_reopening(tmp_path):
    path = tmp_path / "test.db"
    with SqliteStore(path).transaction() as tx:
        run_id = save(tx)
        incident = tx.create_incident("churn", ["a"], opened_by=run_id)
        tx.save_features(run_id, [FEATURE], {"a": incident})

    with SqliteStore(path).transaction() as tx:
        saved = tx.latest_submission("churn", "r")
        assert saved is not None
        assert (saved.revision, saved.decision) == (1, "investigating")
        assert saved.features == [FEATURE]
        assert saved.incidents == {"a": incident}
        assert tx.newest_period_end("churn") == WINDOW.end
        assert tx.open_incidents("churn") == {"a": incident}
        assert tx.latest_submission("fraud", "r") is None


def test_database_refuses_a_second_open_incident_for_a_feature(tmp_path):
    store = SqliteStore(tmp_path / "test.db")
    with pytest.raises(sqlite3.IntegrityError), store.transaction() as tx:
        run_id = save(tx)
        tx.create_incident("churn", ["a"], opened_by=run_id)
        tx.create_incident("churn", ["a"], opened_by=run_id)
    with store.transaction() as tx:
        assert tx.open_incidents("churn") == {}


def test_locked_database_is_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(sqlite, "LOCK_TIMEOUT_SECONDS", 0.05)
    store = SqliteStore(tmp_path / "test.db")
    with store.transaction(), pytest.raises(StoreUnavailable), store.transaction():
        pass


def test_file_that_is_not_a_database_is_unavailable(tmp_path):
    path = tmp_path / "test.db"
    path.write_text("not a database, just some text that is long enough to be read" * 20)
    with pytest.raises(StoreUnavailable):
        SqliteStore(path)


def test_unknown_schema_version_is_refused(tmp_path):
    path = tmp_path / "test.db"
    db = sqlite3.connect(path)
    db.execute("PRAGMA user_version = 99")
    db.close()
    with pytest.raises(StoreUnavailable, match="99"):
        SqliteStore(path)
