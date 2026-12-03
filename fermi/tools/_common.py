"""Helpers shared by several tools (underscore prefix: not a tool module)."""

from datetime import datetime

from .. import timeparse
from ..scheduler import Item

KIND_NAMES = {"timer": "Timer", "alarm": "Alarm", "reminder": "Reminder"}


def until(dt: datetime, ref: datetime) -> str:
    secs = (dt - ref).total_seconds()
    if secs < 0:
        return "overdue"
    if secs < 60:
        return "in <1 min"
    from datetime import timedelta

    return "in " + timeparse.format_duration(timedelta(minutes=round(secs / 60)))


def describe_item(item: Item, ref: datetime, with_id: bool = True) -> str:
    kind = KIND_NAMES.get(item.kind, item.kind.capitalize())
    label = f" “{item.label}”" if item.label else ""
    verb = "ends" if item.kind == "timer" else "at"
    prefix = f"#{item.id} " if with_id else ""
    return f"{prefix}{kind}{label} — {verb} {timeparse.format_clock(item.fire_at, ref)} ({until(item.fire_at, ref)})"


def resolve_time(text: str, ref: datetime, max_days: int = 366, prefer_morning: bool = False) -> datetime:
    from datetime import timedelta

    from .base import ToolError

    try:
        when = timeparse.parse_when(text, ref, prefer_morning=prefer_morning)
    except timeparse.TimeParseError as exc:
        raise ToolError(str(exc)) from exc
    if when - ref > timedelta(days=max_days):
        raise ToolError("that's more than a year away")
    return when
