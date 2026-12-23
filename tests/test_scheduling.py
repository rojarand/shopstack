from __future__ import annotations

from datetime import UTC, datetime

import pytest

from shopstack.scheduling import (
    cron_matches,
    due_slot,
    parse_cron_expression,
    validate_cron_expression,
)


def test_parse_cron_expression_supports_lists_ranges_and_steps() -> None:
    minutes, hours, days, months, weekdays = parse_cron_expression("0,15,30,45 1-5/2 * 1,6 1")

    assert minutes == {0, 15, 30, 45}
    assert hours == {1, 3, 5}
    assert days == set(range(1, 32))
    assert months == {1, 6}
    assert weekdays == {1}


def test_cron_matches_handles_sunday_alias_and_dom_dow_or_semantics() -> None:
    assert cron_matches("7 3 * * 7", datetime(2026, 1, 4, 3, 7, tzinfo=UTC))
    assert cron_matches("0 0 1 * 1", datetime(2026, 1, 1, 0, 0, tzinfo=UTC))
    assert cron_matches("0 0 1 * 1", datetime(2026, 1, 5, 0, 0, tzinfo=UTC))
    assert cron_matches("0 0 1 * 1", datetime(2026, 1, 6, 0, 0, tzinfo=UTC)) is False


def test_due_slot_finds_matching_minute_in_window() -> None:
    moment = datetime(2026, 1, 1, 2, 5, tzinfo=UTC)

    slot = due_slot("0 2 * * *", moment, window_minutes=5)

    assert slot == datetime(2026, 1, 1, 2, 0, tzinfo=UTC)
    assert due_slot("0 2 * * *", moment, window_minutes=4) is None


def test_validate_cron_expression_rejects_invalid_values() -> None:
    validate_cron_expression("0 2 * * *")
    for bad in ("0 2 * *", "60 2 * * *", "0 24 * * *", "*/0 * * * *"):
        with pytest.raises(ValueError):
            validate_cron_expression(bad)
