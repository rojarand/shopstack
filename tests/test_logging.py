from __future__ import annotations

import json
from io import StringIO
from pathlib import Path

import pytest

from shopstack.cli import main
from shopstack.logging import FileLogger, StructuredLogger, host_resources, log_event, redact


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


def test_file_logger_writes_timestamped_json_and_redacts(tmp_path: Path) -> None:
    path = tmp_path / "logs" / "shopstack.log"
    logger = FileLogger(path, secrets=["topsecret"])

    logger.log("applied", detail="using topsecret")
    logger.log("verified", ok=True)

    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2
    assert lines[0]["event"] == "applied"
    assert lines[0]["detail"] == "using [REDACTED]"
    assert "timestamp" in lines[0]
    assert "timestamp" in lines[1]
    assert lines[1]["ok"] is True


def test_log_event_is_noop_without_file_configuration(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("SHOPSTACK_LOG_FILE", raising=False)

    log_event("ignored", value=1)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_cli_logs_command_with_timestamps_when_enabled(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log_path = tmp_path / "shopstack.log"
    monkeypatch.setenv("SHOPSTACK_LOG_FILE", str(log_path))

    assert main(["version"]) == 0

    entries = [
        json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()
    ]
    events = [entry["event"] for entry in entries]
    assert events[0] == "command.start"
    assert "cli.start" in events
    assert "cli.finish" in events
    assert events[-1] == "command.finish"
    assert all("timestamp" in entry for entry in entries)
    finish = next(entry for entry in entries if entry["event"] == "cli.finish")
    assert finish["exit_code"] == 0


def test_host_resources_reports_available_fields() -> None:
    resources = host_resources()

    assert isinstance(resources, dict)
