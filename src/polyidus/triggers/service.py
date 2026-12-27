"""Handles one drift run from start to finish: parse, decide, save."""

import hashlib
import json
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from polyidus.store.sqlite import SqliteStore

from .decision import Plan, decide, is_outdated
from .intake import to_drift_run
from .schemas import DriftRunRequest, DriftRunResponse

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SubmitResult:
    response: DriftRunResponse
    duplicate: bool = False


class DriftRunService:
    def __init__(self, store: SqliteStore, expected_features: Mapping[str, Iterable[str]]):
        """``expected_features`` is what every drift run should contain, by system."""
        self._store = store
        self._expected = expected_features

    def submit(self, req: DriftRunRequest) -> SubmitResult:
        # Outside the transaction, so the database is locked only briefly.
        run = to_drift_run(req, expected=self._expected[req.system])
        request = _canonical_json(req)
        content_hash = hashlib.sha256(request.encode()).hexdigest()

        with self._store.transaction() as tx:
            previous = tx.latest_submission(run.system, run.run_id)
            if previous and previous.content_hash == content_hash:
                original = DriftRunResponse.of(
                    run.run_id,
                    previous.revision,
                    previous.decision,
                    previous.features,
                    previous.incidents,
                )
                return SubmitResult(original, duplicate=True)

            if is_outdated(run, tx.newest_period_end(run.system)):
                plan = Plan("outdated")
            else:
                plan = decide(run, tx.open_incidents(run.system))

            revision = previous.revision + 1 if previous else 1
            drift_run_id = tx.save_run(run, revision, content_hash, plan.decision, request)
            incidents = dict(plan.linked)
            if plan.new:
                incident_id = tx.create_incident(run.system, plan.new, opened_by=drift_run_id)
                incidents |= dict.fromkeys(plan.new, incident_id)
            tx.save_features(drift_run_id, run.features, incidents)
            if plan.recovered:
                tx.mark_recovered(run.system, plan.recovered)

        logger.info(
            "drift run %r for system %r: %s, incidents %s",
            run.run_id,
            run.system,
            plan.decision,
            sorted(set(incidents.values())),
        )
        return SubmitResult(
            DriftRunResponse.of(run.run_id, revision, plan.decision, run.features, incidents)
        )


def _canonical_json(req: DriftRunRequest) -> str:
    """The same content always gives the same text, whatever its key order or spacing."""
    return json.dumps(req.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
