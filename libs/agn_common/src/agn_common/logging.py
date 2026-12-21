"""Structured JSON logs (AP-09; AGN-DOC-19 §9.1).

Each line has ts, level, service, version, logger, msg, trace_id, span_id and request_id; route, status,
duration_ms, event_type and error_code when relevant. Mobile numbers, e-mail addresses, JWTs and the values of
password, OTP, token and secret fields are masked before writing (AGN-DOC-20). Request bodies, images, audio, message
text and assistant questions or answers are never passed to the logger.
"""
import logging
import re
import sys
from contextvars import ContextVar

import structlog

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
user_id_var: ContextVar[str | None] = ContextVar("user_id", default=None)

_REDACT = [
    (re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+"), "[jwt]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[email]"),
    (re.compile(r"\+?91[\s-]?\d{5}[\s-]?\d{5}\b|\b[6-9]\d{9}\b"), "[mobile]"),
    (re.compile(r"(?i)(password|otp|token|secret)(\"?\s*[:=]\s*\"?)[^\s\",}]+"), r"\1\2[redacted]"),
]
_SECRET_KEYS = re.compile(r"(?i)^(password|new_password|otp|token|access_token|refresh_token|id_token|secret"
                          r"|client_secret|api_key|authorization)$")
_KEEP = {"ts", "level", "service", "version", "logger", "trace_id", "span_id", "request_id", "user_id"}


def redact(value: str) -> str:
    for rx, rep in _REDACT:
        value = rx.sub(rep, value)
    return value


def _add_context(_, __, event_dict):
    from agn_common.telemetry import current_ids
    if (rid := request_id_var.get()) is not None:
        event_dict.setdefault("request_id", rid)
    if (uid := user_id_var.get()) is not None:
        event_dict.setdefault("user_id", uid)
    trace_id, span_id = current_ids()
    if trace_id:
        event_dict.setdefault("trace_id", trace_id)
        event_dict.setdefault("span_id", span_id)
    return event_dict


def _logger_field(_, __, event_dict):
    if (name := event_dict.pop("logger_name", None)) is not None:
        event_dict["logger"] = name
    return event_dict


def _redact(_, __, event_dict):
    for key, value in list(event_dict.items()):
        if key in _KEEP:
            continue
        if _SECRET_KEYS.search(key) and value is not None:
            event_dict[key] = "[redacted]"
        elif isinstance(value, str):
            event_dict[key] = redact(value)
    return event_dict


def configure_logging(service: str, level: str = "INFO", json_output: bool = True, version: str = "0.0.0") -> None:
    logging.basicConfig(stream=sys.stdout, level=level, format="%(message)s")
    renderer = structlog.processors.JSONRenderer() if json_output else structlog.dev.ConsoleRenderer()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            _add_context,
            _logger_field,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            _redact,
            structlog.processors.EventRenamer("msg"),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level)),
        cache_logger_on_first_use=True,
    )
    structlog.contextvars.bind_contextvars(service=service, version=version)


def get_logger(name: str | None = None):
    # initial values stay lazy: modules create loggers at import time, before configure_logging runs
    return structlog.get_logger(logger_name=name) if name else structlog.get_logger()
