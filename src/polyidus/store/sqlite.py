"""All database code. It saves what it is told to and holds no decision rules."""

import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from polyidus.core.drift import DriftRun, FeatureDrift
from polyidus.core.incident import Decision

SCHEMA = Path(__file__).with_name("schema.sql")
SCHEMA_VERSION = 1
LOCK_TIMEOUT_SECONDS = 5


class StoreUnavailable(Exception):
    """The database could not do the work. Nothing was saved."""


@dataclass(frozen=True)
class Submission:
    """A drift run as it was saved."""

    revision: int
    content_hash: str
    decision: Decision
    features: list[FeatureDrift]
    incidents: dict[str, int]  # feature -> incident


class Transaction:
    """The operations available inside ``SqliteStore.transaction()``."""

    def __init__(self, connection: sqlite3.Connection):
        self._db = connection
        self._now = _text(datetime.now(UTC))

    def latest_submission(self, system: str, run_id: str) -> Submission | None:
        run = self._db.execute(
            "SELECT id, revision, content_hash, decision FROM drift_runs"
            " WHERE system = ? AND run_id = ? ORDER BY revision DESC LIMIT 1",
            (system, run_id),
        ).fetchone()
        if run is None:
            return None
        rows = self._db.execute(
            "SELECT feature, outcome, method, score, threshold, incident_id"
            " FROM drift_run_features WHERE drift_run_id = ? ORDER BY rowid",
            (run["id"],),
        ).fetchall()
        return Submission(
            revision=run["revision"],
            content_hash=run["content_hash"],
            decision=run["decision"],
            features=[
                FeatureDrift(
                    feature=r["feature"],
                    outcome=r["outcome"],
                    method=r["method"],
                    score=r["score"],
                    threshold=r["threshold"],
                )
                for r in rows
            ],
            incidents={r["feature"]: r["incident_id"] for r in rows if r["incident_id"]},
        )

    def newest_period_end(self, system: str) -> datetime | None:
        row = self._db.execute(
            "SELECT max(period_end) AS newest FROM drift_runs WHERE system = ?", (system,)
        ).fetchone()
        return datetime.fromisoformat(row["newest"]) if row["newest"] else None

    def previous_features(self, system: str, run_id: str) -> list[str]:
        """Every feature in the newest other run, including those already missing from it."""
        rows = self._db.execute(
            "SELECT feature FROM drift_run_features WHERE drift_run_id ="
            " (SELECT id FROM drift_runs WHERE system = ? AND run_id != ?"
            "  AND decision != 'outdated' ORDER BY period_end DESC, id DESC LIMIT 1)"
            " ORDER BY rowid",
            (system, run_id),
        )
        return [r["feature"] for r in rows]

    def open_incidents(self, system: str) -> dict[str, int]:
        """Each feature that is still drifting, and its incident."""
        rows = self._db.execute(
            "SELECT feature, incident_id FROM incident_features"
            " WHERE system = ? AND recovered_at IS NULL",
            (system,),
        )
        return {r["feature"]: r["incident_id"] for r in rows}

    def save_run(
        self, run: DriftRun, revision: int, content_hash: str, decision: Decision, request: str
    ) -> int:
        """Returns the row's ID, which is not the caller's ``run_id``."""
        return self._insert(
            "INSERT INTO drift_runs (system, run_id, revision, content_hash, tool, period_end,"
            " decision, received_at, request) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run.system,
                run.run_id,
                revision,
                content_hash,
                run.tool.value,
                _text(run.current.end),
                decision,
                self._now,
                request,
            ),
        )

    def create_incident(self, system: str, features: Sequence[str], opened_by: int) -> int:
        incident_id = self._insert(
            "INSERT INTO incidents (system, state, opened_by, opened_at)"
            " VALUES (?, 'received', ?, ?)",
            (system, opened_by, self._now),
        )
        self._db.executemany(
            "INSERT INTO incident_features (incident_id, system, feature) VALUES (?, ?, ?)",
            [(incident_id, system, f) for f in features],
        )
        return incident_id

    def save_features(
        self, drift_run_id: int, features: Sequence[FeatureDrift], incidents: Mapping[str, int]
    ) -> None:
        self._db.executemany(
            "INSERT INTO drift_run_features (drift_run_id, feature, outcome, method, score,"
            " threshold, incident_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    drift_run_id,
                    f.feature,
                    f.outcome,
                    f.method,
                    f.score,
                    f.threshold,
                    incidents.get(f.feature),
                )
                for f in features
            ],
        )

    def mark_recovered(self, system: str, features: Sequence[str]) -> None:
        """Also closes each incident whose features have now all recovered."""
        self._db.executemany(
            "UPDATE incident_features SET recovered_at = ?"
            " WHERE system = ? AND feature = ? AND recovered_at IS NULL",
            [(self._now, system, f) for f in features],
        )
        self._db.execute(
            "UPDATE incidents SET closed_at = ? WHERE system = ? AND closed_at IS NULL"
            " AND NOT EXISTS (SELECT 1 FROM incident_features f"
            "                 WHERE f.incident_id = incidents.id AND f.recovered_at IS NULL)",
            (self._now, system),
        )

    def _insert(self, sql: str, values: tuple[object, ...]) -> int:
        row_id = self._db.execute(sql, values).lastrowid
        assert row_id is not None
        return row_id


class SqliteStore:
    def __init__(self, path: Path):
        self._path = path
        with self._connection() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, SCHEMA_VERSION):
                raise StoreUnavailable(
                    f"{path} has schema version {version}; this Polyidus needs {SCHEMA_VERSION}"
                )
            db.execute("PRAGMA journal_mode = WAL")  # reads do not block during a write
            db.executescript(SCHEMA.read_text(encoding="utf-8"))
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        """Everything inside is saved together, or not at all.

        IMMEDIATE takes the write lock before anything is read, so two runs arriving
        together cannot both see "no open incident" and each create one.
        """
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield Transaction(db)
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        try:
            # isolation_level=None: transactions start only where we write BEGIN.
            db = sqlite3.connect(self._path, timeout=LOCK_TIMEOUT_SECONDS, isolation_level=None)
            with closing(db):
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys = ON")
                yield db
        except sqlite3.IntegrityError:
            raise  # a bug in our code, not an outage
        except sqlite3.DatabaseError as e:  # locked, disk full, not a database...
            raise StoreUnavailable(str(e)) from e


def _text(time: datetime) -> str:
    return time.astimezone(UTC).isoformat(timespec="microseconds")
