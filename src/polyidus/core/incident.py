"""What Polyidus does about a drift run (system design, section 5)."""

from typing import Literal

Decision = Literal[
    "investigating",  # a new problem: one incident was opened for it
    "attached",  # only problems that already have an open incident
    "undetermined",  # no problem, but the tool gave no usable verdict for some feature
    "no_drift",
    "outdated",  # older data than already handled: kept as history only
]
