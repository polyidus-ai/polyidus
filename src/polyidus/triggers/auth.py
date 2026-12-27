"""Identifies the caller from its bearer token. Knows nothing about HTTP."""

import hmac
from collections.abc import Mapping
from dataclasses import dataclass

from polyidus.config.models import SubmitterConfig
from polyidus.config.secrets import SecretError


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
    def __init__(self, submitters: Mapping[str, SubmitterConfig]):
        """Reads the tokens. Raises SecretError if one is missing, or two are the same."""
        by_token: dict[str, Submitter] = {}
        for name, config in submitters.items():
            token = config.token.read()
            if other := by_token.get(token):
                raise SecretError(f"submitters {other.name!r} and {name!r} have the same token")
            by_token[token] = Submitter(name, frozenset(config.systems))
        self._submitters = [(token.encode(), s) for token, s in by_token.items()]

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
