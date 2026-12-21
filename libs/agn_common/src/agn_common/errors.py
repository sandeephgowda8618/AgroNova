"""Error model (AGN-DOC-06 §4): one problem+json body shape for every non-2xx response."""
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from agn_common.logging import get_logger, request_id_var

PLATFORM_STATUS = {
    "PLT_VALIDATION_FAILED": 422,
    "PLT_UNAUTHENTICATED": 401,
    "PLT_FORBIDDEN": 403,
    "PLT_NOT_FOUND": 404,
    "PLT_CONFLICT": 409,
    "PLT_IDEMPOTENCY_MISMATCH": 422,
    "PLT_PAYLOAD_TOO_LARGE": 413,
    "PLT_RATE_LIMITED": 429,
    "PLT_SERVICE_UNAVAILABLE": 503,
    "PLT_TIMEOUT": 504,
    "PLT_INTERNAL": 500,
}
DEFAULT_MESSAGES = {
    "PLT_VALIDATION_FAILED": "Some fields are missing or invalid.",
    "PLT_UNAUTHENTICATED": "Please sign in again.",
    "PLT_FORBIDDEN": "You do not have permission to do this.",
    "PLT_NOT_FOUND": "We could not find what you asked for.",
    "PLT_CONFLICT": "This was changed by someone else. Refresh and try again.",
    "PLT_IDEMPOTENCY_MISMATCH": "This request key was already used for a different request.",
    "PLT_PAYLOAD_TOO_LARGE": "The upload is too large.",
    "PLT_RATE_LIMITED": "Too many requests. Please wait and try again.",
    "PLT_SERVICE_UNAVAILABLE": "This feature is temporarily unavailable. Please try again shortly.",
    "PLT_TIMEOUT": "This took too long. Please try again.",
    "PLT_INTERNAL": "Something went wrong on our side.",
}
log = get_logger(__name__)


# Domain codes (AGN-DOC-06 §4.2). Codes listed with "422 / 429" default to 422; rate cases pass 429 explicitly.
DOMAIN_STATUS = {
    "AST_DOCUMENT_REJECTED": 422, "AST_RATE_LIMITED": 429,
    "COM_ALREADY_REPORTED": 409, "COM_EDIT_WINDOW_CLOSED": 409, "COM_LIMIT_EXCEEDED": 422, "COM_SELF_VOTE": 403,
    "COM_VERIFY_FORBIDDEN": 403,
    "DIS_NOT_A_LEAF": 422, "DIS_POOR_QUALITY": 422, "DIS_PROMOTION_REFUSED": 409, "DIS_UNSUPPORTED_IMAGE": 415,
    "DLR_INVALID_RADIUS": 422, "DLR_REVIEW_NOT_ELIGIBLE": 403,
    "IDN_ACCOUNT_LOCKED": 423, "IDN_CONFIRMATION_FAILED": 403, "IDN_DUPLICATE_ACCOUNT": 409,
    "IDN_EVIDENCE_INVALID": 422, "IDN_RESET_TOKEN_INVALID": 400, "IDN_TOKEN_EXPIRED": 401, "IDN_TOKEN_REUSED": 401,
    "IDN_WEAK_PASSWORD": 422,
    "MKT_ALERT_LIMIT": 409,
    "MSG_GROUP_LIMIT": 409, "MSG_LIMIT_EXCEEDED": 422, "MSG_NOT_PERMITTED": 403, "MSG_WINDOW_CLOSED": 409,
    "VOX_AUDIO_INVALID": 422,
}


class AgnError(Exception):
    """Raise anywhere in a service; rendered as the AGN-DOC-06 §4 error body."""

    def __init__(
        self,
        code: str,
        message: str | None = None,
        *,
        http_status: int | None = None,
        details: list[dict[str, Any]] | None = None,
        rule: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.code = code
        self.http_status = http_status or PLATFORM_STATUS.get(code) or DOMAIN_STATUS.get(code, 400)
        self.message = message or DEFAULT_MESSAGES.get(code, code)
        self.details = details or []
        self.rule = rule
        self.headers = headers or {}
        super().__init__(f"{code}: {self.message}")


class CommittingError(AgnError):
    """A refusal whose side effects must persist (failed-login counters, revocations, rejected uploads).
    agn_common.db.run_tx commits before re-raising it."""


def error_body(code: str, message: str, http_status: int, details=None, rule=None) -> dict:
    body: dict[str, Any] = {
        "code": code,
        "message": message,
        "http_status": http_status,
        "details": details or [],
        "request_id": request_id_var.get(),
    }
    if rule:
        body["rule"] = rule
    return {"error": body}


def _response(code, message, status, details=None, rule=None, headers=None) -> JSONResponse:
    return JSONResponse(
        error_body(code, message, status, details, rule),
        status_code=status,
        media_type="application/problem+json",
        headers=headers,
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AgnError)
    async def _agn(_: Request, exc: AgnError):
        return _response(exc.code, exc.message, exc.http_status, exc.details, exc.rule, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        details = [
            {"field": ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]), "reason": e["type"].upper()}
            for e in exc.errors()
        ]
        return _response("PLT_VALIDATION_FAILED", DEFAULT_MESSAGES["PLT_VALIDATION_FAILED"], 422, details)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        code = {401: "PLT_UNAUTHENTICATED", 403: "PLT_FORBIDDEN", 404: "PLT_NOT_FOUND", 405: "PLT_NOT_FOUND",
                413: "PLT_PAYLOAD_TOO_LARGE", 429: "PLT_RATE_LIMITED"}.get(exc.status_code, "PLT_INTERNAL")
        return _response(code, DEFAULT_MESSAGES[code], exc.status_code)

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception):
        log.exception("unhandled_error", error=repr(exc))
        return _response("PLT_INTERNAL", DEFAULT_MESSAGES["PLT_INTERNAL"], 500)
