"""The rules that turn a drift run into a plan. No database, no HTTP.

``decide`` only says what should happen; the service carries it out.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from polyidus.core.drift import DriftRun
from polyidus.core.incident import Decision

PROBLEMS = ("drifted", "missing")


@dataclass(frozen=True)
class Plan:
    decision: Decision
    linked: dict[str, int] = field(default_factory=dict)  # feature -> its open incident
    new: list[str] = field(default_factory=list)  # features for ONE new incident
    recovered: list[str] = field(default_factory=list)


def is_outdated(run: DriftRun, newest_period_end: datetime | None) -> bool:
    """True if a run about newer data was already handled.

    Compares the data periods, not when the jobs ran: last week's job can be rerun today.
    """
    return newest_period_end is not None and run.current.end < newest_period_end


def decide(run: DriftRun, open_incidents: Mapping[str, int]) -> Plan:
    linked: dict[str, int] = {}
    new: list[str] = []
    recovered: list[str] = []
    for f in run.features:
        incident_id = open_incidents.get(f.feature)
        if f.outcome in PROBLEMS:
            if incident_id is None:
                new.append(f.feature)
            else:
                linked[f.feature] = incident_id
        elif f.outcome == "ok" and incident_id is not None:
            recovered.append(f.feature)
        # "warning" and "unknown" neither open an incident nor prove a recovery.

    decision: Decision
    if new:
        decision = "investigating"
    elif linked:
        decision = "attached"
    elif any(f.outcome == "unknown" for f in run.features):
        decision = "undetermined"
    else:
        decision = "no_drift"
    return Plan(decision, linked, new, recovered)
