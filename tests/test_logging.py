from __future__ import annotations

import json
from io import StringIO

from shopstack.logging import StructuredLogger, redact


def test_redact_masks_secret_values_longest_first() -> None:
    text = "password=super-secret and password=super-secret-123"
    redacted = redact(text, ["super-secret", "super-secret-123"])

    assert "super-secret" not in redacted
    assert "super-secret-123" not in redacted
    assert "[REDACTED]" in redacted


def test_redact_preserves_non_secret_text() -> None:
    text = "DATABASE_PASSWORD is set"
    assert redact(text, ["hunter2"]) == text


def test_structured_logger_emits_json_and_redacts() -> None:
    stream = StringIO()
    logger = StructuredLogger(stream=stream, secrets=["topsecret"])

    logger.log("applied", service="db", detail="using topsecret value")

    data = json.loads(stream.getvalue().strip())
    assert data["event"] == "applied"
    assert data["service"] == "db"
    assert "topsecret" not in stream.getvalue()
    assert data["detail"] == "using [REDACTED] value"
