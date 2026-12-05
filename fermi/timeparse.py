"""Deterministic parsing of durations and times. The model passes natural-language strings; we resolve them."""

import re
from datetime import datetime, timedelta, tzinfo
from functools import lru_cache
from zoneinfo import ZoneInfo

import tzlocal


class TimeParseError(ValueError):
    pass


@lru_cache(maxsize=1)
def local_tz() -> tzinfo:
    return ZoneInfo(tzlocal.get_localzone_name())


def now() -> datetime:
    return datetime.now(local_tz())


# ---- durations -------------------------------------------------------------------

_NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "twenty-five": 25, "thirty": 30, "forty": 40, "forty-five": 45, "fifty": 50, "sixty": 60,
    "ninety": 90, "a couple of": 2, "a couple": 2, "a few": 3, "couple of": 2, "couple": 2, "few": 3,
}
_UNIT_SECONDS = {
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "d": 86400, "day": 86400, "days": 86400,
}
_num_alt = "|".join(sorted((re.escape(w) for w in _NUMBER_WORDS), key=len, reverse=True))
_unit_alt = "|".join(sorted(_UNIT_SECONDS, key=len, reverse=True))
_PART = re.compile(
    rf"(?:(?P<dnum>\d+(?:\.\d+)?)\s*|(?<![a-z])(?P<wnum>{_num_alt})\s+)"
    rf"(?:and\s+a\s+half\s+)?(?P<unit>{_unit_alt})(?![a-z])"
    rf"(?P<half>\s+and\s+a\s+half)?",
    re.IGNORECASE,
)
_CLOCK = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{2})$")  # h:mm:ss or mm:ss


def parse_duration(text: str) -> timedelta:
    """'10m', '1h30m', '1 hour 30 minutes', 'ninety seconds', 'half an hour', '2.5 hours', '05:00'."""
    s = text.strip().lower()
    s = re.sub(r"^(for|in)\s+", "", s)
    if not s:
        raise TimeParseError("empty duration")

    if s in ("half an hour", "half hour", "a half hour"):
        return timedelta(minutes=30)
    if s in ("quarter of an hour", "a quarter of an hour", "quarter hour", "a quarter hour"):
        return timedelta(minutes=15)

    m = _CLOCK.match(s)
    if m:
        h, mins, secs = int(m.group(1) or 0), int(m.group(2)), int(m.group(3))
        return timedelta(hours=h, minutes=mins, seconds=secs)

    total = 0.0
    for part in _PART.finditer(s):
        if part.group("dnum"):
            value = float(part.group("dnum"))
        else:
            value = float(_NUMBER_WORDS[part.group("wnum").lower()])
        if "and a half" in part.group(0):
            value += 0.5
        total += value * _UNIT_SECONDS[part.group("unit").lower()]

    leftover = _PART.sub("", s)
    leftover = re.sub(r"\band\b|[,\s]", "", leftover)
    if total <= 0 or leftover:
        if re.fullmatch(r"\d+", s):  # bare number: minutes is the overwhelmingly common meaning
            return timedelta(minutes=int(s))
        raise TimeParseError(f"couldn't understand the duration '{text}'")
    return timedelta(seconds=round(total))


def format_duration(td: timedelta) -> str:
    secs = int(round(td.total_seconds()))
    days, secs = divmod(secs, 86400)
    hours, secs = divmod(secs, 3600)
    mins, secs = divmod(secs, 60)
    parts = []
    if days:
        parts.append(f"{days} day{'s' if days != 1 else ''}")
    if hours:
        parts.append(f"{hours} hr")
    if mins:
        parts.append(f"{mins} min")
    if secs:
        parts.append(f"{secs} sec")
    return " ".join(parts) or "0 sec"


# ---- points in time -------------------------------------------------------------------

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_WEEKDAY_ABBR = {d[:3]: i for i, d in enumerate(_WEEKDAYS)} | {"tues": 1, "thur": 3, "thurs": 3}
_CLOCK_TOKEN = re.compile(
    r"(?<![\d:/.])(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?\s*(?P<ampm>a\.?m\.?|p\.?m\.?)(?![a-z])"  # 4pm, 4:15 p.m.
    r"|(?<![\d:/.])(?P<h2>\d{1,2})[:.](?P<m2>\d{2})(?![\d])"                                   # 16:30, 4.15
    r"|\bat\s+(?P<h3>\d{1,2})(?![\d:]|\s*[ap]\.?m)"                                             # at 5
    r"|(?<![\d:])(?P<h4>[01]\d|2[0-3])(?P<m4>[0-5]\d)\s*(?:hrs|hours|h)\b",                     # 1730 hrs
    re.IGNORECASE,
)
_NAMED_TIMES = {"noon": (12, 0), "midday": (12, 0), "midnight": (0, 0)}
_PERIODS = {"morning": (9, "am"), "afternoon": (3, "pm"), "evening": (6, "pm"), "tonight": (8, "pm"),
            "night": (9, "pm")}
# "7 in the morning", "seven this evening", "8 tonight": an hour named just before a time of day.
_HOUR_WORDS = {w: n for w, n in _NUMBER_WORDS.items() if w.isalpha() and len(w) > 2 and 1 <= n <= 12}
_HOUR_BEFORE_PERIOD = re.compile(
    rf"(?<![\d:/.])(?<!at )\b(?P<h>\d{{1,2}}|{'|'.join(_HOUR_WORDS)})\s+"
    r"(?=(?:in\s+the\s+|this\s+|at\s+)?(?:morning|afternoon|evening|night)\b|tonight\b)"
)
_MONTH_BEFORE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s*$")


def _hour_before_period(m: re.Match) -> str:
    if _MONTH_BEFORE.search(m.string[: m.start()]):
        return m.group(0)  # "dec 7 in the morning": 7 is the day
    h = m.group("h")
    return f"at {_HOUR_WORDS.get(h, h)} "


_FILLER = re.compile(r"\b(at|on|in|the|by|for|of|o'?clock|this)\b|[,]", re.IGNORECASE)


def _resolve_day(day_text: str, ref: datetime) -> tuple[datetime, bool, int]:
    """Return (date at midnight, explicit, roll_days) for the day part of a time expression.
    roll_days: how far to move forward if the resolved time has already passed (7 for a bare weekday)."""
    t = day_text.strip()
    midnight = ref.replace(hour=0, minute=0, second=0, microsecond=0)
    if not t or t in ("today",):
        return midnight, bool(t), 0
    if t in ("tomorrow", "tmrw", "tmr"):
        return midnight + timedelta(days=1), True, 0
    if t in ("day after tomorrow",):
        return midnight + timedelta(days=2), True, 0
    m = re.fullmatch(r"(next\s+)?([a-z]+)", t)
    if m:
        word = m.group(2)
        idx = _WEEKDAYS.index(word) if word in _WEEKDAYS else _WEEKDAY_ABBR.get(word)
        if idx is not None:
            ahead = (idx - ref.weekday()) % 7
            if ahead == 0 and m.group(1):
                ahead = 7
            return midnight + timedelta(days=ahead), True, 7 if ahead == 0 else 0
    import dateparser  # slow import (~1-2 s); only needed for calendar dates like "dec 25"

    parsed = dateparser.parse(
        t, settings={"PREFER_DATES_FROM": "future", "RELATIVE_BASE": ref.replace(tzinfo=None),
                     "REQUIRE_PARTS": ["day"]},
    )
    if parsed is None:
        raise TimeParseError(f"couldn't understand '{day_text}' as a date or time")
    return datetime(parsed.year, parsed.month, parsed.day, tzinfo=ref.tzinfo), True, 0


def parse_when(text: str, ref: datetime | None = None, prefer_morning: bool = False) -> datetime:
    """Resolve '4:15 PM', 'in 20 minutes', 'tomorrow at 9', 'friday 6pm', 'tonight at 8', 'dec 25 10am',
    'noon', 'at 5' to an aware datetime in the future.

    Bare hours without am/pm: with no day given, the next occurrence (5 at 16:05 -> 17:00 today);
    with a day given, 7-11 are morning, 12 is noon, 1-6 are afternoon/evening
    (prefer_morning, used for alarms: 1-11 are morning).
    """
    ref = ref or now()
    s = " ".join(text.strip().lower().split())
    s = re.sub(r"^(at|on|for|by)\s+", "", s)
    if not s:
        raise TimeParseError("empty time")
    if re.fullmatch(r"\d{1,2}", s):
        s = f"at {s}"  # bare hour
    elif re.fullmatch(r"([01]\d|2[0-3])[0-5]\d", s):
        s = f"{s[:2]}:{s[2:]}"  # 0930 -> 09:30

    s = re.sub(r"\bhalf past (\d{1,2})\b", r"\1:30", s)
    s = re.sub(r"\bquarter past (\d{1,2})\b", r"\1:15", s)
    s = re.sub(r"\bquarter to (\d{1,2})\b", lambda m: f"{(int(m.group(1)) - 1) % 12 or 12}:45", s)
    s = _HOUR_BEFORE_PERIOD.sub(_hour_before_period, s)

    rel = re.fullmatch(r"(?:in|after)\s+(.+?)(?:\s+from\s+now)?", s) or re.fullmatch(r"(.+?)\s+from\s+now", s)
    if rel:
        try:
            return ref + parse_duration(rel.group(1))
        except TimeParseError:
            if s.endswith("from now"):
                raise  # otherwise it may be "in the evening" etc.

    hour = minute = None
    ampm = None
    explicit_24h = False
    m = _CLOCK_TOKEN.search(s)
    if m:
        if m.group("h") is not None:
            hour, minute = int(m.group("h")), int(m.group("m") or 0)
            ampm = "pm" if m.group("ampm").startswith("p") else "am"
        elif m.group("h2") is not None:
            hour, minute = int(m.group("h2")), int(m.group("m2"))
            explicit_24h = hour > 12 or m.group("h2").startswith("0")
        elif m.group("h3") is not None:
            hour, minute = int(m.group("h3")), 0
        else:
            hour, minute = int(m.group("h4")), int(m.group("m4"))
            explicit_24h = True
        rest = (s[: m.start()] + " " + s[m.end():]).strip()
    else:
        rest = s

    period = None
    for word, (h, ap) in _PERIODS.items():
        if re.search(rf"\b{word}\b", rest):
            period = ap
            rest = re.sub(rf"\b(this\s+)?{word}\b", " ", rest)
            if word == "tonight":
                rest += " today"
            if hour is None:
                hour, minute = h, 0
                ampm = ap
            break
    for word, (h, mi) in _NAMED_TIMES.items():
        if re.search(rf"\b{word}\b", rest):
            rest = re.sub(rf"\b{word}\b", " ", rest)
            if hour is None:
                hour, minute, explicit_24h = h, mi, True

    rest = " ".join(_FILLER.sub(" ", rest).split())
    rest = re.sub(r"\btoday\b(.*\btoday\b)?", "today", rest).strip()
    day, day_explicit, roll = _resolve_day(rest, ref)

    if hour is None:
        if not day_explicit:
            raise TimeParseError(f"couldn't find a time in '{text}'")
        hour, minute = 9, 0  # "tomorrow" alone -> 9 AM

    if minute is None or not (0 <= minute < 60) or hour > 23:
        raise TimeParseError(f"invalid time in '{text}'")
    if ampm or period:
        ap = ampm or period
        if hour > 12:
            raise TimeParseError(f"invalid time in '{text}'")
        hour = hour % 12 + (12 if ap == "pm" else 0)
        candidates = [hour]
    elif explicit_24h or hour == 0 or hour > 12:
        candidates = [hour]
    elif day_explicit and rest != "today":
        candidates = [hour if 7 <= hour <= 12 or prefer_morning else hour + 12]  # "tomorrow at 5" -> 5 PM, "at 9" -> 9 AM
    else:
        candidates = [hour % 12, hour % 12 + 12]  # next occurrence of e.g. 5:00 or 17:00

    options = sorted(day.replace(hour=h, minute=minute) for h in candidates)
    future = [o for o in options if o > ref]
    if future:
        return future[0]
    if roll:
        return options[0] + timedelta(days=roll)  # "wednesday 3pm" asked on Wednesday at 4 PM -> next week
    if day_explicit:
        raise TimeParseError(f"{format_clock(options[-1], ref)} has already passed")
    return options[0] + timedelta(days=1)  # implicit today and already past -> tomorrow


# ---- clock formatting ----------------------------------------------------------------

def format_clock(dt: datetime, ref: datetime | None = None) -> str:
    """'4:15 PM today (Wed 2 Dec)' / '9:00 AM tomorrow (Thu 3 Dec)' / '9:00 AM Fri 11 Dec'."""
    ref = ref or now()
    dt = dt.astimezone(ref.tzinfo)
    clock = dt.strftime("%I:%M %p").lstrip("0")
    if dt.second and (dt - ref) < timedelta(minutes=10):
        clock = dt.strftime("%I:%M:%S %p").lstrip("0")
    day = f"{dt:%a} {dt.day} {dt:%b}"
    delta_days = (dt.date() - ref.date()).days
    if delta_days == 0:
        return f"{clock} today ({day})"
    if delta_days == 1:
        return f"{clock} tomorrow ({day})"
    if dt.year != ref.year:
        return f"{clock} {day} {dt.year}"
    return f"{clock} {day}"


def format_short_clock(dt: datetime, ref: datetime | None = None) -> str:
    """Compact form for toasts: '4:15 PM', or '9:00 AM Thu 3 Dec' when not today."""
    ref = ref or now()
    dt = dt.astimezone(ref.tzinfo)
    clock = dt.strftime("%I:%M %p").lstrip("0")
    if dt.date() == ref.date():
        return clock
    return f"{clock} {dt:%a} {dt.day} {dt:%b}"
