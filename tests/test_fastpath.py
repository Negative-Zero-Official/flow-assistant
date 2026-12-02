from datetime import timedelta
from unittest.mock import patch

import pytest

from flow_assistant import fastpath, timeparse
from flow_assistant.win.apps import App

from .conftest import NOW


@pytest.fixture(autouse=True)
def fixed_env():
    apps = [App("Spotify", "id.spotify"), App("Visual Studio Code", "id.vscode"), App("Notepad", "id.notepad")]
    with patch("flow_assistant.win.apps.AppIndex.apps", return_value=apps), \
         patch("flow_assistant.win.audio.get_volume", return_value=(50, False)), \
         patch.object(timeparse, "now", return_value=NOW):
        yield


@pytest.mark.parametrize("query,calls", [
    ("timer 10m", [("set_timer", {"duration": "10m"})]),
    ("set a 10 minute timer", [("set_timer", {"duration": "10 minute"})]),
    ("timer for 25 minutes for the pasta", [("set_timer", {"duration": "25 minutes", "label": "pasta"})]),
    ("5 min timer", [("set_timer", {"duration": "5 min"})]),
    ("alarm 6:30am", [("set_alarm", {"time": "6:30am"})]),
    ("set an alarm for tomorrow at 7 called gym", [("set_alarm", {"time": "tomorrow at 7", "label": "gym"})]),
    ("wake me up at 6", [("set_alarm", {"time": "at 6"})]),
    ("remind me at 5 to call home", [("set_reminder", {"time": "at 5", "text": "call home"})]),
    ("remind me to call home at 5", [("set_reminder", {"time": "at 5", "text": "call home"})]),
    ("remind me in 20 minutes to check the oven", [("set_reminder", {"time": "in 20 minutes", "text": "check the oven"})]),
    ("remind me to look at the stars at 9pm", [("set_reminder", {"time": "at 9pm", "text": "look at the stars"})]),
    ("Mute", [("mute", {})]),
    ("unmute", [("unmute", {})]),
    ("volume 40", [("set_volume", {"level": 40})]),
    ("volume up", [("change_volume", {"delta": 10})]),
    ("vol -5", [("change_volume", {"delta": -5})]),
    ("next track", [("media_control", {"action": "next"})]),
    ("pause", [("media_control", {"action": "play_pause"})]),
    ("lock", [("power", {"action": "lock"})]),
    ("shut down", [("power", {"action": "shutdown"})]),
    ("status", [("system_status", {})]),
    ("timers", [("list_scheduled", {})]),
    ("todos", [("todo_list", {})]),
    ("todo buy milk", [("todo_add", {"text": "buy milk"})]),
    ("note call the bank", [("note_add", {"text": "call the bank"})]),
    ("15% of 240", [("calculate", {"expression": "15% of 240"})]),
    ("what is 12*7", [("calculate", {"expression": "12*7"})]),
    ("2^10", [("calculate", {"expression": "2^10"})]),
    ("open spotify", [("open_app", {"name": "spotify"})]),
    ("open vs code", [("open_app", {"name": "vs code"})]),
    ("open downloads", [("open_folder", {"folder": "downloads"})]),
    ("open github.com", [("open_url", {"url": "github.com"})]),
    ("search best pizza near me", [("web_search", {"query": "best pizza near me"})]),
    ("youtube lofi beats", [("web_search", {"query": "lofi beats", "engine": "youtube"})]),
])
def test_matches(registry, ctx, query, calls):
    m = fastpath.match(query, ctx, registry)
    assert m is not None, query
    assert m.calls == calls


@pytest.mark.parametrize("query", [
    "set a 10 minute timer and open spotify",  # multi-step -> model
    "what is the capital of france",
    "open the pod bay doors",  # no such app -> model
    "timer pasta",  # no duration
    "play despacito",
    "remind me to call mom",  # no time
    "volume 150",
    "how much vram does a 9b model need",
    "",
])
def test_falls_through_to_model(registry, ctx, query):
    assert fastpath.match(query, ctx, registry) is None


def test_summary_is_the_preview(registry, ctx):
    m = fastpath.match("timer 10m", ctx, registry)
    assert m.summary == "Set timer — 10 min, ends 4:15 PM today (Wed 2 Dec)"
    m = fastpath.match("volume 40", ctx, registry)
    assert m.summary == "Set volume to 40% (now 50%)"


def test_cancel_uses_schedule(registry, ctx):
    assert fastpath.match("cancel the tea timer", ctx, registry) is None  # nothing scheduled
    ctx.scheduler.add("timer", NOW + timedelta(minutes=5), "tea")
    m = fastpath.match("cancel the tea timer", ctx, registry)
    assert m.calls == [("cancel_scheduled", {"target": "the tea timer"})]
    assert m.summary.startswith("Cancel Timer “tea”")


def test_timer_trailing_label(ctx, registry):
    m = fastpath.match("timer 10 min tea", ctx, registry)
    assert m.calls == [("set_timer", {"duration": "10 min", "label": "tea"})]


@pytest.mark.parametrize("q", ["remind me friday at 6pm to book tickets", "remind me to book tickets friday at 6pm"])
def test_reminder_weekday(ctx, registry, q):
    (call,) = fastpath.match(q, ctx, registry).calls
    assert call == ("set_reminder", {"time": "friday at 6pm", "text": "book tickets"})
