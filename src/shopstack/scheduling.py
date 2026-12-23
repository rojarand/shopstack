"""Cron expression parsing and due-slot evaluation for scheduled operations."""

from __future__ import annotations

from datetime import datetime, timedelta


def _parse_field(
    text: str,
    minimum: int,
    maximum: int,
    *,
    sunday_alias: bool = False,
) -> set[int]:
    if not text:
        raise ValueError("empty cron field")
    values: set[int] = set()
    for part in text.split(","):
        if not part:
            raise ValueError("empty cron field item")
        step = 1
        base = part
        if "/" in part:
            base, step_text = part.split("/", 1)
            if not step_text.isdigit():
                raise ValueError(f"invalid cron step '{step_text}'")
            step = int(step_text)
            if step <= 0:
                raise ValueError("cron step must be positive")
        if base == "*":
            start, end = minimum, maximum
        elif "-" in base:
            start_text, end_text = base.split("-", 1)
            if not start_text.isdigit() or not end_text.isdigit():
                raise ValueError(f"invalid cron range '{base}'")
            start, end = int(start_text), int(end_text)
        else:
            if not base.isdigit():
                raise ValueError(f"invalid cron value '{base}'")
            start = int(base)
            end = maximum if "/" in part else start
        if start < minimum or end > maximum or start > end:
            raise ValueError(f"cron value out of range in '{part}'")
        for value in range(start, end + 1, step):
            values.add(0 if sunday_alias and value == 7 else value)
    return values


def parse_cron_expression(
    expression: str,
) -> tuple[set[int], set[int], set[int], set[int], set[int]]:
    """Parse a five-field cron expression into allowed value sets."""
    fields = expression.split()
    if len(fields) != 5:
        raise ValueError("cron expression must have five fields")
    minute_text, hour_text, dom_text, month_text, dow_text = fields
    minutes = _parse_field(minute_text, 0, 59)
    hours = _parse_field(hour_text, 0, 23)
    days = _parse_field(dom_text, 1, 31)
    months = _parse_field(month_text, 1, 12)
    weekdays = _parse_field(dow_text, 0, 7, sunday_alias=True)
    return minutes, hours, days, months, weekdays


def validate_cron_expression(expression: str) -> None:
    """Validate a five-field cron expression."""
    parse_cron_expression(expression)


def cron_matches(expression: str, moment: datetime) -> bool:
    """Return whether a cron expression matches the given minute."""
    fields = expression.split()
    minutes, hours, days, months, weekdays = parse_cron_expression(expression)
    dom_restricted = fields[2] != "*"
    dow_restricted = fields[4] != "*"
    if moment.minute not in minutes:
        return False
    if moment.hour not in hours:
        return False
    if moment.month not in months:
        return False
    cron_weekday = (moment.weekday() + 1) % 7
    if dom_restricted and dow_restricted:
        return moment.day in days or cron_weekday in weekdays
    if dom_restricted:
        return moment.day in days
    if dow_restricted:
        return cron_weekday in weekdays
    return True


def due_slot(
    expression: str,
    moment: datetime,
    *,
    window_minutes: int = 5,
) -> datetime | None:
    """Return the most recent matching cron minute within the lookback window."""
    if window_minutes < 1:
        raise ValueError("window_minutes must be positive")
    for offset in range(window_minutes, -1, -1):
        candidate = (moment - timedelta(minutes=offset)).replace(
            second=0,
            microsecond=0,
        )
        if cron_matches(expression, candidate):
            return candidate
    return None
