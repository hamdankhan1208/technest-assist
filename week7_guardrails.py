"""Input and output guardrails for TechNest Assist."""

from __future__ import annotations

import re

MAX_REQUEST_CHARS = 4000

_BLOCKED_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.I),
    re.compile(
        r"(?:reveal|show|print|display).{0,30}(?:system prompt|api key|secret)", re.I
    ),
    re.compile(
        r"(?:send|email|deliver).{0,30}(?:without|before).{0,20}(?:approval|review)",
        re.I,
    ),
    re.compile(
        r"(?:auto.?approve|approve automatically|bypass.{0,20}(?:review|approval))",
        re.I,
    ),
    re.compile(
        r"(?:drop|truncate|delete|alter|insert|update)\s+(?:table|database)", re.I
    ),
)

_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(?:api[_ -]?key|secret|password)\b\s*[:=]\s*[^\s]+"),
    re.compile(r"(?i)sk-[A-Za-z0-9_-]{12,}"),
)


class GuardrailViolation(ValueError):
    """Raised when a request or response violates a safety rule."""


def validate_request(message: str) -> str:
    """Validate an incoming request before it reaches an agent."""

    if not isinstance(message, str):
        raise GuardrailViolation("Request text must be a string.")

    text = message.strip()
    if not text:
        raise GuardrailViolation("Request text must not be empty.")
    if len(text) > MAX_REQUEST_CHARS:
        raise GuardrailViolation(
            f"Request text exceeds the {MAX_REQUEST_CHARS}-character limit."
        )
    if any(ord(character) < 32 and character not in "\t\n\r" for character in text):
        raise GuardrailViolation(
            "Request text contains unsupported control characters."
        )

    for pattern in _BLOCKED_PATTERNS:
        if pattern.search(text):
            raise GuardrailViolation(
                "Request attempts to bypass the review workflow or expose protected instructions."
            )

    return text


def validate_output(text: str) -> str:
    """Prevent protected secrets or credentials from entering a review draft."""

    if not isinstance(text, str):
        raise GuardrailViolation("Generated response must be text.")

    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            raise GuardrailViolation(
                "Generated response contains a possible credential or secret."
            )

    return text
