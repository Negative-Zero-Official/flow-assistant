import pytest

from fermi.timeparse import TimeParseError, format_clock, parse_when

from .conftest import NOW  # Wed 2 Dec 2026, 16:05


@pytest.mark.parametrize(
    "text,expected",
    [
        ("4:15 PM", "4:15 PM today (Wed 2 Dec)"),
        ("4:15pm", "4:15 PM today (Wed 2 Dec)"),
        ("3 pm", "3:00 PM tomorrow (Thu 3 Dec)"),  # already past today -> tomorrow
        ("at 5", "5:00 PM today (Wed 2 Dec)"),  # bare hour -> next occurrence
        ("5", "5:00 PM today (Wed 2 Dec)"),
        ("at 11", "11:00 PM today (Wed 2 Dec)"),
        ("4:00", "4:00 AM tomorrow (Thu 3 Dec)"),
        ("17:30", "5:30 PM today (Wed 2 Dec)"),
        ("0930", "9:30 AM tomorrow (Thu 3 Dec)"),
        ("tomorrow at 9", "9:00 AM tomorrow (Thu 3 Dec)"),
        ("tomorrow at 5", "5:00 PM tomorrow (Thu 3 Dec)"),
        ("tomorrow", "9:00 AM tomorrow (Thu 3 Dec)"),
        ("tomorrow morning", "9:00 AM tomorrow (Thu 3 Dec)"),
        ("tomorrow evening at 7", "7:00 PM tomorrow (Thu 3 Dec)"),
        ("7am tomorrow", "7:00 AM tomorrow (Thu 3 Dec)"),
        ("2 pm tomorrow", "2:00 PM tomorrow (Thu 3 Dec)"),
        ("tonight at 8", "8:00 PM today (Wed 2 Dec)"),
        ("tonight", "8:00 PM today (Wed 2 Dec)"),
        ("this evening", "6:00 PM today (Wed 2 Dec)"),
        ("in the evening", "6:00 PM today (Wed 2 Dec)"),
        ("5:45 in the evening", "5:45 PM today (Wed 2 Dec)"),
        ("7 in the morning", "7:00 AM tomorrow (Thu 3 Dec)"),
        ("9 in the morning", "9:00 AM tomorrow (Thu 3 Dec)"),
        ("seven in the morning", "7:00 AM tomorrow (Thu 3 Dec)"),
        ("at 7 in the morning", "7:00 AM tomorrow (Thu 3 Dec)"),
        ("tomorrow at 7 in the morning", "7:00 AM tomorrow (Thu 3 Dec)"),
        ("7 in the evening", "7:00 PM today (Wed 2 Dec)"),
        ("8 tonight", "8:00 PM today (Wed 2 Dec)"),
        ("10 at night", "10:00 PM today (Wed 2 Dec)"),
        ("friday 6 in the evening", "6:00 PM Fri 4 Dec"),
        ("dec 7 in the morning", "9:00 AM Mon 7 Dec"),  # 7 is the day here
        ("noon", "12:00 PM tomorrow (Thu 3 Dec)"),
        ("midnight", "12:00 AM tomorrow (Thu 3 Dec)"),
        ("half past 5", "5:30 PM today (Wed 2 Dec)"),
        ("quarter to 6", "5:45 PM today (Wed 2 Dec)"),
        ("friday 6pm", "6:00 PM Fri 4 Dec"),
        ("friday", "9:00 AM Fri 4 Dec"),
        ("next monday at 10", "10:00 AM Mon 7 Dec"),
        ("monday 2pm", "2:00 PM Mon 7 Dec"),
        ("wednesday 6pm", "6:00 PM today (Wed 2 Dec)"),
        ("wed 3pm", "3:00 PM Wed 9 Dec"),  # today's 3 PM passed -> next week
        ("dec 25 10am", "10:00 AM Fri 25 Dec"),
        ("25 december at 7:30 pm", "7:30 PM Fri 25 Dec"),
        ("1 jan 2027 9am", "9:00 AM Fri 1 Jan 2027"),
        ("in 20 minutes", "4:25 PM today (Wed 2 Dec)"),
        ("in an hour", "5:05 PM today (Wed 2 Dec)"),
        ("30 minutes from now", "4:35 PM today (Wed 2 Dec)"),
    ],
)
def test_parse_when(text, expected):
    assert format_clock(parse_when(text, NOW), NOW) == expected


@pytest.mark.parametrize("text", ["", "soon", "blah", "today at 3pm", "25:00", "13pm"])
def test_parse_when_rejects(text):
    with pytest.raises(TimeParseError):
        parse_when(text, NOW)


@pytest.mark.parametrize("text", ["friday at 6pm", "on friday at 6pm", "Friday at 6 PM", "friday at 6 p.m."])
def test_at_hour_with_ampm(text):
    assert parse_when(text, NOW) == NOW.replace(day=4, hour=18, minute=0)


def test_alarm_prefers_morning_with_explicit_day():
    assert parse_when("6:30 tomorrow", NOW).hour == 18
    assert parse_when("6:30 tomorrow", NOW, prefer_morning=True) == NOW.replace(day=3, hour=6, minute=30)
    assert parse_when("tomorrow at 6pm", NOW, prefer_morning=True).hour == 18
