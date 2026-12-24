"""Identifies the caller from its bearer token. Knows nothing about HTTP."""

import hmac
from dataclasses import dataclass

from polyidus.config import Config


class Unauthorized(Exception):
    """The token is missing or not recognized."""


class Forbidden(Exception):
    """The caller may not submit for this system."""


@dataclass(frozen=True)
class Submitter:
    name: str
    systems: frozenset[str]

    def require_access(self, system: str) -> None:
        if system not in self.systems:
            # The same message for both cases, so callers cannot discover system names.
            raise Forbidden("unknown system, or not allowed for this token")


class Authenticator:
    def __init__(self, config: Config):
        self._submitters = [
            (s.token.get_secret_value().encode(), Submitter(name, s.systems))
            for name, s in config.submitters.items()
        ]

    def authenticate(self, token: str | None) -> Submitter:
        given = (token or "").encode()
        found = None
        for expected, submitter in self._submitters:
            # compare_digest takes the same time wherever the first difference is.
            if hmac.compare_digest(given, expected):
                found = submitter
        if found is None:
            raise Unauthorized("missing or unrecognized token")
        return found
