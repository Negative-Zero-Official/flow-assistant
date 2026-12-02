from datetime import datetime, timedelta

import pytest

from flow_assistant import timeparse
from flow_assistant.timeparse import TimeParseError, format_clock, format_duration, parse_duration


@pytest.mark.parametrize(
    "text,expected",
    [
        ("10m", timedelta(minutes=10)),
        ("10 min", timedelta(minutes=10)),
        ("10 minutes", timedelta(minutes=10)),
        ("1h30m", timedelta(hours=1, minutes=30)),
        ("1 hour 30 minutes", timedelta(hours=1, minutes=30)),
        ("1 hour and 30 minutes", timedelta(hours=1, minutes=30)),
        ("2.5 hours", timedelta(hours=2, minutes=30)),
        ("90 seconds", timedelta(seconds=90)),
        ("ninety seconds", timedelta(seconds=90)),
        ("five minutes", timedelta(minutes=5)),
        ("a minute", timedelta(minutes=1)),
        ("an hour", timedelta(hours=1)),
        ("half an hour", timedelta(minutes=30)),
        ("an hour and a half", timedelta(hours=1, minutes=30)),
        ("one and a half hours", timedelta(hours=1, minutes=30)),
        ("for 20 minutes", timedelta(minutes=20)),
        ("in 3 hrs", timedelta(hours=3)),
        ("05:00", timedelta(minutes=5)),
        ("1:00:00", timedelta(hours=1)),
        ("15", timedelta(minutes=15)),
        ("2 days", timedelta(days=2)),
        ("1h 5m 10s", timedelta(hours=1, minutes=5, seconds=10)),
    ],
)
def test_parse_duration(text, expected):
    assert parse_duration(text) == expected


@pytest.mark.parametrize("text", ["", "soon", "pasta", "10 bananas", "minutes"])
def test_parse_duration_rejects(text):
    with pytest.raises(TimeParseError):
        parse_duration(text)


def test_format_duration():
    assert format_duration(timedelta(minutes=12)) == "12 min"
    assert format_duration(timedelta(hours=1, minutes=30)) == "1 hr 30 min"
    assert format_duration(timedelta(seconds=45)) == "45 sec"
    assert format_duration(timedelta(days=1, hours=2)) == "1 day 2 hr"


def test_format_clock_today_and_tomorrow():
    tz = timeparse.local_tz()
    ref = datetime(2026, 12, 2, 16, 0, tzinfo=tz)
    assert format_clock(datetime(2026, 12, 2, 16, 15, tzinfo=tz), ref) == "4:15 PM today (Wed 2 Dec)"
    assert format_clock(datetime(2026, 12, 3, 9, 0, tzinfo=tz), ref) == "9:00 AM tomorrow (Thu 3 Dec)"
    assert format_clock(datetime(2026, 12, 11, 9, 0, tzinfo=tz), ref) == "9:00 AM Fri 11 Dec"
