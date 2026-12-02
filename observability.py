"""Optional Langfuse tracing and Prometheus metrics for TechNest Assist."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Any, Iterator
from urllib.request import Request, urlopen

from prometheus_client import Counter, Histogram

LOGGER = logging.getLogger(__name__)
_ACTIVE_OBSERVATION: ContextVar[Any | None] = ContextVar(
    "technest_active_langfuse_observation", default=None
)
_EMAIL_PATTERN = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_PHONE_PATTERN = re.compile(r"(?<!\w)\+?\d[\d ().-]{7,}\d(?!\w)")
_SECRET_PATTERN = re.compile(
    r"(?i)\b(api[_ -]?key|secret|password)\b\s*[:=]\s*[^\s,;]+|\bsk-[A-Za-z0-9_-]{12,}"
)
_LANGFUSE_CLIENT: Any | None = None
_LANGFUSE_CONFIG: tuple[str, str, str] | None = None
_LANGFUSE_DISABLED_CONFIG: tuple[str, str, str] | None = None
_LANGFUSE_CLIENT_LOCK = threading.Lock()


def sanitize_trace_value(value: Any) -> Any:
    """Redact common personal and credential data before sending trace payloads."""

    if isinstance(value, str):
        value = _EMAIL_PATTERN.sub("[REDACTED_EMAIL]", value)
        value = _PHONE_PATTERN.sub("[REDACTED_PHONE]", value)
        return _SECRET_PATTERN.sub(r"\1=[REDACTED]", value)
    if isinstance(value, dict):
        return {
            key: (
                "[REDACTED]"
                if re.search(r"(?i)(?:api[_ -]?key|secret|password|token)", str(key))
                else sanitize_trace_value(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [sanitize_trace_value(item) for item in value]
    return value


@contextmanager
def trace_observation(
    *,
    name: str,
    as_type: str,
    input: Any = None,
    model: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> Iterator[Any | None]:
    """Create a typed child observation under the active request trace."""

    parent = _ACTIVE_OBSERVATION.get()
    if parent is None or not hasattr(parent, "start_observation"):
        yield None
        return

    parameters: dict[str, Any] = {
        "name": name,
        "as_type": as_type,
        "input": sanitize_trace_value(input),
        "metadata": metadata or {},
    }
    if model:
        parameters["model"] = model
    try:
        observation = parent.start_observation(**parameters)
    except Exception as error:
        LOGGER.warning(
            "Langfuse observation %s could not be started (%s).",
            name,
            type(error).__name__,
        )
        yield None
        return

    token = _ACTIVE_OBSERVATION.set(observation)
    try:
        yield observation
    except Exception as error:
        try:
            observation.update(level="ERROR", status_message=type(error).__name__)
        except Exception:
            LOGGER.exception("Failed to record Langfuse observation error status.")
        raise
    finally:
        _ACTIVE_OBSERVATION.reset(token)
        try:
            observation.end()
        except Exception:
            LOGGER.exception("Failed to end Langfuse observation %s.", name)


def _langfuse_config() -> tuple[str, str, str] | None:
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "")
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", "")
    base_url = os.getenv(
        "LANGFUSE_BASE_URL",
        os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com"),
    )
    if not public_key or not secret_key:
        return None
    return public_key, secret_key, base_url


def _get_langfuse_client() -> Any | None:
    """Initialize and authenticate the process-wide client once per configuration."""

    global _LANGFUSE_CLIENT, _LANGFUSE_CONFIG, _LANGFUSE_DISABLED_CONFIG

    config = _langfuse_config()
    if config is None or config == _LANGFUSE_DISABLED_CONFIG:
        return None
    if config == _LANGFUSE_CONFIG:
        return _LANGFUSE_CLIENT

    with _LANGFUSE_CLIENT_LOCK:
        if config == _LANGFUSE_DISABLED_CONFIG:
            return None
        if config == _LANGFUSE_CONFIG:
            return _LANGFUSE_CLIENT

        public_key, secret_key, base_url = config
        try:
            import langfuse

            if not os.getenv("LANGFUSE_BASE_URL"):
                os.environ["LANGFUSE_BASE_URL"] = base_url
            get_client = getattr(langfuse, "get_client", None)
            if get_client is not None:
                client = get_client()
            else:
                client = langfuse.Langfuse(
                    public_key=public_key,
                    secret_key=secret_key,
                    host=base_url,
                )

            auth_check = getattr(client, "auth_check", None)
            if auth_check is not None and not auth_check():
                raise RuntimeError("Langfuse auth_check returned false.")
        except Exception as error:
            _LANGFUSE_CLIENT = None
            _LANGFUSE_CONFIG = None
            _LANGFUSE_DISABLED_CONFIG = config
            LOGGER.warning(
                "Langfuse authentication failed (%s); tracing is disabled until "
                "the credentials or base URL change and the app restarts.",
                type(error).__name__,
            )
            return None

        _LANGFUSE_CLIENT = client
        _LANGFUSE_CONFIG = config
        _LANGFUSE_DISABLED_CONFIG = None
        return client


REQUESTS = Counter(
    "technest_requests_total",
    "TechNest requests processed by route and outcome.",
    ["request_type", "outcome"],
    registry=None,
)
GUARDRAIL_BLOCKS = Counter(
    "technest_guardrail_blocks_total",
    "Requests blocked by guardrails.",
    registry=None,
)
ROUTE_DURATION = Histogram(
    "technest_route_duration_seconds",
    "Request routing duration in seconds.",
    ["request_type"],
    registry=None,
)
REVIEW_DECISIONS = Counter(
    "technest_review_decisions_total",
    "Session-local human review decisions.",
    ["decision"],
    registry=None,
)


class RequestTrace:
    """Best-effort Langfuse trace; tracing is disabled without credentials."""

    def __init__(self, message: str) -> None:
        self.started = time.perf_counter()
        self.trace: Any | None = None
        self.client: Any | None = None
        self.legacy_trace_api = False
        self.context_token: Token[Any | None] | None = None
        self.client = _get_langfuse_client()
        if self.client is None:
            return

        try:
            start_observation = getattr(self.client, "start_observation", None)
            if start_observation is not None:
                self.trace = start_observation(
                    name="technest-assist-request",
                    as_type="chain",
                    input={"user_message": sanitize_trace_value(message)},
                    metadata={
                        "application": "technest-assist",
                        "environment": os.getenv(
                            "LANGFUSE_TRACING_ENVIRONMENT", "development"
                        ),
                    },
                )
                self.context_token = _ACTIVE_OBSERVATION.set(self.trace)
            else:
                create_trace = getattr(self.client, "trace", None)
                if create_trace is None:
                    raise RuntimeError(
                        "Installed Langfuse SDK exposes neither start_observation "
                        "nor the legacy trace method."
                    )
                self.legacy_trace_api = True
                self.trace = create_trace(
                    name="technest-assist-request",
                    input={"user_message": sanitize_trace_value(message)},
                    metadata={"application": "technest-assist"},
                )
        except Exception as error:
            self.trace = None
            if self.context_token is not None:
                _ACTIVE_OBSERVATION.reset(self.context_token)
                self.context_token = None
            LOGGER.warning(
                "Langfuse tracing could not be started (%s); continuing without tracing.",
                type(error).__name__,
            )

    def finish(self, state: dict[str, Any]) -> None:
        duration = time.perf_counter() - self.started
        request_type = str(state.get("request_type", "unsupported"))
        ROUTE_DURATION.labels(request_type=request_type).observe(duration)
        if state.get("guardrail_blocked"):
            GUARDRAIL_BLOCKS.inc()
            outcome = "blocked"
        elif state.get("review_status") == "pending_review":
            outcome = "pending_review"
        else:
            outcome = "completed"
        REQUESTS.labels(request_type=request_type, outcome=outcome).inc()

        try:
            if self.trace is not None:
                self.trace.update(
                    output=sanitize_trace_value(
                        {
                            "response": state.get("response", ""),
                            "request_type": request_type,
                            "agent": state.get("agent", "unknown"),
                            "review_status": state.get(
                                "review_status", "pending_review"
                            ),
                        }
                    ),
                    metadata={
                        "duration_seconds": round(duration, 6),
                        "guardrail_blocked": bool(state.get("guardrail_blocked")),
                    },
                )
                if not self.legacy_trace_api:
                    self.trace.end()
                flush = getattr(self.client, "flush", None)
                if flush:
                    flush()
        except Exception as error:
            LOGGER.warning(
                "Langfuse tracing could not be completed (%s).",
                type(error).__name__,
            )
        finally:
            if self.context_token is not None:
                _ACTIVE_OBSERVATION.reset(self.context_token)
                self.context_token = None

        endpoint = os.getenv("TECHNEST_METRICS_ENDPOINT")
        if endpoint:
            payload = (f"request_type={request_type}&outcome={outcome}").encode("ascii")
            try:
                request = Request(
                    endpoint.rstrip("/") + "/record",
                    data=payload,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    method="POST",
                )
                urlopen(request, timeout=0.5).close()
            except Exception:
                pass


def record_review_decision(decision: str) -> None:
    """Record an approved/rejected session-local review decision."""

    if decision in ("approved", "rejected"):
        REVIEW_DECISIONS.labels(decision=decision).inc()
        endpoint = os.getenv("TECHNEST_METRICS_ENDPOINT")
        if endpoint:
            payload = f"kind=review&decision={decision}".encode("ascii")
            try:
                request = Request(
                    endpoint.rstrip("/") + "/record",
                    data=payload,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    method="POST",
                )
                urlopen(request, timeout=0.5).close()
            except Exception:
                pass
