"""Rule-based fast path for unambiguous commands (no model call).

Each rule turns the query into tool calls; a match only counts if every call validates (e.g. the duration
parses, the app name matches confidently). Anything else goes to the model. Fast-path results still go
through the panel's preview/confirm, just instantly.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from . import timeparse
from .tools import Registry, ToolChoice, ToolContext, ToolError


@dataclass(frozen=True)
class FastMatch:
    calls: list[tuple[str, dict]]  # (tool name, raw args)
    summary: str  # shown as the Flow Launcher subtitle while typing


Rule = Callable[[str], list[tuple[str, dict]] | None]
_rules: list[Rule] = []


def rule(fn: Rule) -> Rule:
    _rules.append(fn)
    return fn


def _clean_label(s: str | None) -> str | None:
    if not s:
        return None
    s = re.sub(r"^(the|my|a)\s+", "", s.strip())
    return s or None


# ---- time ----------------------------------------------------------------------------------

_LABEL_SPLIT = r"(?:\s+(?:for|called|named|labell?ed)\s+(?P<label>[a-z][\w\s'-]*))?"


@rule
def _timer(q: str):
    m = (re.fullmatch(rf"(?:(?:set|start)\s+(?:a\s+)?)?timer\s+(?:for\s+)?(?P<dur>.+?){_LABEL_SPLIT}", q)
         or re.fullmatch(rf"(?:(?:set|start)\s+(?:a\s+)?)?(?P<dur>[\w.:\s]+?)[\s-]+timer{_LABEL_SPLIT}", q))
    if not m:
        return None
    dur, label = m.group("dur"), m.group("label")
    words = dur.split()
    for cut in range(len(words), 0, -1):  # "timer 10 min tea": trailing words become the label
        try:
            timeparse.parse_duration(" ".join(words[:cut]))
        except timeparse.TimeParseError:
            continue
        if cut < len(words):
            if label:
                return None
            dur, label = " ".join(words[:cut]), " ".join(words[cut:])
        break
    else:
        return None
    args = {"duration": dur}
    if label := _clean_label(label):
        args["label"] = label
    return [("set_timer", args)]


@rule
def _alarm(q: str):
    m = (re.fullmatch(rf"(?:set\s+(?:an?\s+)?)?alarm\s+(?:for\s+|at\s+)?(?P<time>.+?){_LABEL_SPLIT}", q)
         or re.fullmatch(r"wake me(?: up)?\s+(?P<time>.+?)(?P<label>)", q))
    if not m:
        return None
    try:
        timeparse.parse_when(m.group("time"))
    except timeparse.TimeParseError:
        return None
    args = {"time": m.group("time")}
    if label := _clean_label(m.group("label")):
        args["label"] = label
    return [("set_alarm", args)]


_TIME_START = (r"(?:at|in|on|by|tomorrow|tonight|today|this|next|after|noon|midnight"
               r"|(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?)\b")


@rule
def _reminder(q: str):
    m = re.fullmatch(r"remind me\s+(.+)", q)
    if not m:
        return None
    rest = m.group(1)
    # "remind me <time> to <text>"
    for sep in re.finditer(r"\s+(?:to|about|that)\s+", rest):
        when, text = rest[: sep.start()], rest[sep.end():]
        if re.match(_TIME_START, when) and _parses(when) and text:
            return [("set_reminder", {"time": when, "text": text})]
    # "remind me to <text> <time>": try each possible split point, leftmost time phrase first
    t = re.match(r"(?:to|about|that)\s+(.+)", rest)
    if t:
        body = t.group(1)
        for start in re.finditer(rf"\s+{_TIME_START}", body):
            text, when = body[: start.start()], body[start.start():].strip()
            if text and _parses(when):
                return [("set_reminder", {"time": when, "text": text})]
    return None


def _parses(when: str) -> bool:
    try:
        timeparse.parse_when(when)
        return True
    except timeparse.TimeParseError:
        return False


@rule
def _list_scheduled(q: str):
    if re.fullmatch(r"(?:list|show)?\s*(?:my\s+)?(?:timers|alarms|reminders|scheduled|schedule)|what'?s scheduled", q):
        return [("list_scheduled", {})]
    return None


@rule
def _cancel(q: str):
    m = re.fullmatch(r"(?:cancel|delete|remove|stop)\s+(?P<target>.*\b(?:timers?|alarms?|reminders?))", q)
    if m:
        return [("cancel_scheduled", {"target": m.group("target")})]
    return None


# ---- system --------------------------------------------------------------------------------

@rule
def _volume(q: str):
    if q in ("mute", "mute audio", "mute sound", "mute volume"):
        return [("mute", {})]
    if q in ("unmute", "unmute audio", "unmute sound"):
        return [("unmute", {})]
    if m := re.fullmatch(r"(?:set\s+)?(?:the\s+)?(?:volume|vol)\s+(?:to\s+)?(\d{1,3})\s*%?", q):
        level = int(m.group(1))
        return [("set_volume", {"level": level})] if level <= 100 else None
    if m := re.fullmatch(r"(?:turn\s+)?(?:the\s+)?(?:volume|vol)\s+(up|down)(?:\s+(?:by\s+)?(\d{1,3}))?", q):
        delta = int(m.group(2) or 10)
        return [("change_volume", {"delta": delta if m.group(1) == "up" else -delta})]
    if m := re.fullmatch(r"(?:volume|vol)\s*([+-])\s*(\d{1,3})", q):
        return [("change_volume", {"delta": int(m.group(1) + m.group(2))})]
    return None


_MEDIA = {"play": "play_pause", "pause": "play_pause", "resume": "play_pause", "play pause": "play_pause",
          "play/pause": "play_pause", "next": "next", "next track": "next", "next song": "next", "skip": "next",
          "skip song": "next", "previous": "previous", "prev": "previous", "previous track": "previous",
          "previous song": "previous", "stop music": "stop"}


@rule
def _media(q: str):
    return [("media_control", {"action": _MEDIA[q]})] if q in _MEDIA else None


_POWER = {"lock": "lock", "lock screen": "lock", "lock the screen": "lock", "lock pc": "lock",
          "lock computer": "lock", "sleep": "sleep", "go to sleep": "sleep", "restart": "restart",
          "reboot": "restart", "restart pc": "restart", "shutdown": "shutdown", "shut down": "shutdown",
          "shut down pc": "shutdown", "power off": "shutdown"}


@rule
def _power(q: str):
    return [("power", {"action": _POWER[q]})] if q in _POWER else None


@rule
def _status(q: str):
    if q in ("status", "system status", "gpu", "vram", "gpu status", "vram usage", "system info"):
        return [("system_status", {})]
    return None


# ---- productivity ----------------------------------------------------------------------------

@rule
def _todo(q: str):
    if q in ("todos", "todo", "todo list", "to-do list", "to do list", "show todos", "my todos", "list todos"):
        return [("todo_list", {})]
    if m := re.fullmatch(r"(?:add\s+)?(?:a\s+)?(?:todo|to-do|to do)\s*:?\s+(.+)", q):
        return [("todo_add", {"text": m.group(1)})]
    if m := re.fullmatch(r"(?:done|finished|completed?)\s*:?\s+(?:todo\s+|to-do\s+)?(.+)", q):
        return [("todo_done", {"item": m.group(1)})]
    return None


@rule
def _note(q: str):
    if m := re.fullmatch(r"(?:add\s+(?:a\s+)?note|note|take\s+(?:a\s+)?note)\s*:?\s+(.+)", q):
        return [("note_add", {"text": m.group(1)})]
    return None


_ARITH = re.compile(r"[\d\s.,+\-*/x×÷^()%]+|[\d\s.,]+%\s*of\s*[\d\s.,]+")


@rule
def _calc(q: str):
    expr = re.sub(r"^(?:calc|calculate|compute|what'?s|what is|=)\s*", "", q).rstrip("?= ")
    if _ARITH.fullmatch(expr) and re.search(r"\d", expr) and re.search(r"[+\-*/x×÷^%]", expr):
        return [("calculate", {"expression": expr})]
    return None


# ---- apps / web ---------------------------------------------------------------------------------

@rule
def _search(q: str):
    if m := re.fullmatch(r"(?:search|google|look up|search for)\s+(?:on\s+|for\s+)?(youtube|wikipedia|github)\s+"
                         r"(?:for\s+)?(.+)", q):
        return [("web_search", {"query": m.group(2), "engine": m.group(1)})]
    if m := re.fullmatch(r"(youtube|wikipedia)\s+(.+)", q):
        return [("web_search", {"query": m.group(2), "engine": m.group(1)})]
    if m := re.fullmatch(r"(?:search|google|look up|search for)\s+(?:for\s+)?(.+)", q):
        return [("web_search", {"query": m.group(1)})]
    return None


@rule
def _open(q: str):
    m = re.fullmatch(r"(?:open|launch|start|run)\s+(?:the\s+|my\s+)?(.+)", q)
    if not m:
        return None
    target = m.group(1)
    if re.match(r"https?://", target) or re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", target):
        return [("open_url", {"url": target})]
    if re.search(r"\bfolder\b", target) or re.fullmatch(r"[a-z]:\\.*", target) or target in (
            "downloads", "documents", "desktop", "pictures", "music", "videos"):
        return [("open_folder", {"folder": target})]
    return [("open_app", {"name": target})]


# ---- entry point --------------------------------------------------------------------------------

def match(query: str, ctx: ToolContext, registry: Registry) -> FastMatch | None:
    q = " ".join(query.lower().strip().rstrip(".!").split())
    if not q:
        return None
    if re.search(r"\b(and|then|also|after that|plus)\b", q) and not _calc(q):
        return None  # possibly multi-step: let the model plan it
    for r in _rules:
        calls = r(q)
        if not calls:
            continue
        descriptions = []
        for name, raw in calls:
            tool = registry.get(name)
            if tool is None:
                return None
            try:
                args = tool.prepare(raw, ctx)
                descriptions.append(tool.describe(args, ctx))
            except ToolChoice as choice:
                descriptions.append(choice.prompt)
            except (ToolError, Exception):
                return None  # not confident: let the model handle it
        return FastMatch(calls, "; ".join(descriptions))
    return None
