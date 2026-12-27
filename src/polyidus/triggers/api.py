"""POST /v1/drift-runs. The only file that chooses HTTP status codes."""

import logging
from collections.abc import Mapping
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from polyidus.config.models import SubmitterConfig
from polyidus.store.sqlite import StoreUnavailable

from .auth import Authenticator, Forbidden, Submitter, Unauthorized
from .parsers.base import ParseError, format_path
from .schemas import DriftRunRequest, DriftRunResponse, ErrorDetail, ErrorResponse
from .service import DriftRunService

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 1024 * 1024

bearer = HTTPBearer(auto_error=False, description="The submitter's token")
RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {"model": DriftRunResponse, "description": "Already saved; the original response"},
    401: {"model": ErrorResponse, "description": "Missing or unrecognized token"},
    403: {"model": ErrorResponse, "description": "Unknown system, or not allowed"},
    413: {"model": ErrorResponse, "description": "Body over 1 MB"},
    422: {"model": ErrorResponse, "description": "Invalid request or tool result"},
    503: {"model": ErrorResponse, "description": "Not saved; retry"},
}


def create_app(submitters: Mapping[str, SubmitterConfig], service: DriftRunService) -> FastAPI:
    app = FastAPI(title="Polyidus")
    app.add_middleware(BodyLimit, max_bytes=MAX_BODY_BYTES)
    authenticator = Authenticator(submitters)

    def current_submitter(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> Submitter:
        return authenticator.authenticate(credentials.credentials if credentials else None)

    @app.post("/v1/drift-runs", status_code=202, responses=RESPONSES)
    def submit_drift_run(
        req: DriftRunRequest,
        submitter: Annotated[Submitter, Depends(current_submitter)],
        response: Response,
    ) -> DriftRunResponse:
        submitter.require_access(req.system)
        result = service.submit(req)
        if result.duplicate:
            response.status_code = 200
        return result.response

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.exception_handler(Unauthorized)
    def unauthorized(_: Request, e: Unauthorized) -> JSONResponse:
        return _error(401, ErrorDetail(message=str(e)), headers={"WWW-Authenticate": "Bearer"})

    @app.exception_handler(Forbidden)
    def forbidden(_: Request, e: Forbidden) -> JSONResponse:
        return _error(403, ErrorDetail(path="system", message=str(e)))

    @app.exception_handler(ParseError)
    def unparsable(_: Request, e: ParseError) -> JSONResponse:
        return _error(422, ErrorDetail(path=e.path, message=e.message))

    @app.exception_handler(StoreUnavailable)
    def unavailable(_: Request, e: StoreUnavailable) -> JSONResponse:
        logger.error("drift run not saved: %s", e)
        return _error(503, ErrorDetail(message="not saved; retry later"))

    @app.exception_handler(RequestValidationError)
    def invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        # Unlike FastAPI's default, this does not echo the submitted values back.
        return _error(
            422,
            *(
                ErrorDetail(path=format_path(d["loc"][1:]) or None, message=d["msg"])
                for d in e.errors()
            ),
        )

    return app


def _error(
    status: int, *details: ErrorDetail, headers: dict[str, str] | None = None
) -> JSONResponse:
    body = ErrorResponse(errors=list(details)).model_dump(exclude_none=True)
    return JSONResponse(body, status_code=status, headers=headers)


class BodyLimit:
    """Reads at most ``max_bytes`` of a request body, then answers 413."""

    def __init__(self, app: ASGIApp, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        body = b""
        more = True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > self.max_bytes:
                too_large = ErrorDetail(message=f"body is over {self.max_bytes} bytes")
                await _error(413, too_large)(scope, receive, send)
                return

        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)
