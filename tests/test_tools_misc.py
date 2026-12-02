import json
from unittest.mock import patch

import pytest

from flow_assistant.tools import ToolChoice, ToolError
from flow_assistant.tools.calculate import evaluate, format_number
from flow_assistant.win.apps import App, score_name

# ---- calculate ------------------------------------------------------------------------------


@pytest.mark.parametrize("expr,expected", [
    ("2+2", "4"), ("(12.5*4)/3", "16.66666667"), ("15% of 240", "36"), ("2^10", "1,024"),
    ("sqrt(2)", "1.414213562"), ("10 x 3", "30"), ("1,000 * 3", "3,000"), ("-5 + 3", "-2"),
    ("7 // 2", "3"), ("7 % 3", "1"), ("pi * 2", "6.283185307"), ("factorial(5)", "120"),
])
def test_calculate(registry, ctx, expr, expected):
    tool = registry.get("calculate")
    args = tool.prepare({"expression": expr}, ctx)
    assert args["result"] == expected
    assert not tool.requires_confirmation


@pytest.mark.parametrize("expr", [
    "__import__('os').system('echo hi')", "open('x')", "().__class__", "a + 1", "1/0", "9**9**9",
    "factorial(10000)", "lambda: 1", "[1,2]", "'abc' * 3",
])
def test_calculate_rejects_unsafe_or_huge(expr):
    with pytest.raises(ToolError):
        evaluate(expr)


def test_format_number():
    assert format_number(1234567) == "1,234,567"
    assert format_number(2.0) == "2"


# ---- answer / clipboard ------------------------------------------------------------------------

def test_answer_is_read_only_and_marked(registry, ctx):
    tool = registry.get("answer")
    assert not tool.requires_confirmation and tool.shows_answer
    assert tool.execute(tool.prepare({"text": "42"}, ctx), ctx) == "42"


def test_copy_to_clipboard(registry, ctx):
    tool = registry.get("copy_to_clipboard")
    args = tool.prepare({"text": "x" * 200}, ctx)
    assert tool.describe(args, ctx).endswith("…”")
    with patch("flow_assistant.win.clipboard.set_text") as set_text:
        assert tool.execute(args, ctx) == "Copied to clipboard"
        set_text.assert_called_once_with("x" * 200)


# ---- urls / search ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("github.com", "https://github.com"), ("https://example.com/a?b=1", "https://example.com/a?b=1"),
    ("docs.python.org/3/", "https://docs.python.org/3/"),
])
def test_open_url(registry, ctx, raw, expected):
    tool = registry.get("open_url")
    args = tool.prepare({"url": raw}, ctx)
    assert args["url"] == expected
    with patch("webbrowser.open") as wb:
        tool.execute(args, ctx)
        wb.assert_called_once_with(expected)


@pytest.mark.parametrize("raw", ["javascript:alert(1)", "file:///C:/Windows", "not a url", "ftp://x.com"])
def test_open_url_rejects(registry, ctx, raw):
    with pytest.raises(ToolError):
        registry.get("open_url").prepare({"url": raw}, ctx)


def test_web_search(registry, ctx):
    tool = registry.get("web_search")
    args = tool.prepare({"query": "rtx 5070 vram"}, ctx)
    assert args["url"] == "https://www.google.com/search?q=rtx+5070+vram"
    assert tool.describe(args, ctx) == "Search Google for “rtx 5070 vram”"
    yt = tool.prepare({"query": "lofi", "engine": "youtube"}, ctx)
    assert yt["url"].startswith("https://www.youtube.com/results?search_query=lofi")
    with pytest.raises(ToolError):
        tool.prepare({"query": "x", "engine": "altavista"}, ctx)


# ---- apps / folders ----------------------------------------------------------------------------

FAKE_APPS = [App(n, f"id.{n}") for n in (
    "Spotify", "Visual Studio Code", "Visual Studio", "Developer PowerShell for VS", "PowerShell 7 (x64)",
    "Windows PowerShell 5.1", "OBS Studio", "Obsidian", "Adobe Photoshop 2025", "Photos", "Uninstall Spotify",
    "Notepad", "Notepad++",
)]


@pytest.fixture
def fake_index():
    with patch("flow_assistant.win.apps.AppIndex.apps", return_value=FAKE_APPS):
        yield


@pytest.mark.parametrize("query,expected", [
    ("spotify", "Spotify"), ("vs code", "Visual Studio Code"), ("obs", "OBS Studio"),
    ("photoshop", "Adobe Photoshop 2025"), ("notepad", "Notepad"), ("music", "Spotify"),
])
def test_open_app_confident(registry, ctx, fake_index, query, expected):
    tool = registry.get("open_app")
    args = tool.prepare({"name": query}, ctx)
    assert args["app"] == expected
    assert tool.describe(args, ctx) == f"Open {expected}"
    with patch("os.startfile") as start:
        tool.execute(args, ctx)
        start.assert_called_once_with(f"shell:AppsFolder\\id.{expected}")


def test_open_app_ambiguous(registry, ctx, fake_index):
    with pytest.raises(ToolChoice) as exc:
        registry.get("open_app").prepare({"name": "powershell"}, ctx)
    assert {label for label, _ in exc.value.options} >= {"PowerShell 7 (x64)", "Windows PowerShell 5.1"}


def test_open_app_unknown(registry, ctx, fake_index):
    with pytest.raises(ToolError):
        registry.get("open_app").prepare({"name": "dishwasher"}, ctx)


def test_score_name_penalises_uninstallers():
    assert score_name("spotify", "Spotify") > score_name("spotify", "Uninstall Spotify")


def test_open_folder(registry, ctx, tmp_path):
    tool = registry.get("open_folder")
    assert tool.prepare({"folder": "projects"}, ctx)["path"] == str(tmp_path)
    assert tool.prepare({"folder": str(tmp_path)}, ctx)["path"] == str(tmp_path)
    downloads = tool.prepare({"folder": "my downloads folder"}, ctx)
    assert downloads["name"] == "downloads"
    with pytest.raises(ToolError):
        tool.prepare({"folder": "C:/definitely/not/here"}, ctx)
    with pytest.raises(ToolError):
        tool.prepare({"folder": "xyzzy"}, ctx)


# ---- system ------------------------------------------------------------------------------------

def test_volume_tools(registry, ctx):
    with patch("flow_assistant.win.audio.get_volume", return_value=(65, False)):
        sv = registry.get("set_volume")
        assert sv.describe(sv.prepare({"level": 40}, ctx), ctx) == "Set volume to 40% (now 65%)"
        assert sv.prepare({"level": "40"}, ctx)["level"] == 40
        cv = registry.get("change_volume")
        assert cv.describe(cv.prepare({"delta": -10}, ctx), ctx) == "Lower volume by 10 (now 65%)"
    with pytest.raises(ToolError):
        sv.prepare({"level": 150}, ctx)
    with pytest.raises(ToolError):
        cv.prepare({"delta": 0}, ctx)
    with patch("flow_assistant.win.audio.set_mute") as set_mute:
        registry.get("mute").execute({}, ctx)
        set_mute.assert_called_once_with(True)


def test_media_control(registry, ctx):
    tool = registry.get("media_control")
    assert tool.describe(tool.prepare({"action": "next"}, ctx), ctx) == "Next track"
    with pytest.raises(ToolError):
        tool.prepare({"action": "rewind"}, ctx)
    with patch("flow_assistant.tools.media_control.press_media_key") as press:
        tool.execute({"action": "play_pause"}, ctx)
        press.assert_called_once_with(0xB3)


def test_power_has_countdown(registry, ctx):
    tool = registry.get("power")
    assert tool.requires_confirmation
    assert tool.countdown_for({"action": "shutdown"}) == 10
    assert tool.countdown_for({"action": "lock"}) == 3
    assert "unsaved work" in tool.describe(tool.prepare({"action": "restart"}, ctx), ctx)
    with pytest.raises(ToolError):
        tool.prepare({"action": "hibernate"}, ctx)


def test_system_status_read_only(registry):
    assert not registry.get("system_status").requires_confirmation


# ---- notes / todos -----------------------------------------------------------------------------

def test_note_add(registry, ctx, tmp_path):
    tool = registry.get("note_add")
    tool.execute(tool.prepare({"text": "call the  bank"}, ctx), ctx)
    tool.execute(tool.prepare({"text": "second"}, ctx), ctx)
    lines = (tmp_path / "notes.md").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# Notes"
    assert lines[2].endswith("— call the bank") and lines[3].endswith("— second")


def test_todos(registry, ctx, tmp_path):
    add, lst, done = registry.get("todo_add"), registry.get("todo_list"), registry.get("todo_done")
    assert lst.execute({}, ctx) == "Nothing on the to-do list."
    for text in ("buy milk", "buy bread", "file taxes"):
        add.execute(add.prepare({"text": text}, ctx), ctx)
    assert lst.execute({}, ctx) == "#1 buy milk\n#2 buy bread\n#3 file taxes"
    args = done.prepare({"item": "taxes"}, ctx)
    assert done.describe(args, ctx) == "Mark done: #3 “file taxes”"
    done.execute(args, ctx)
    with pytest.raises(ToolChoice):
        done.prepare({"item": "buy"}, ctx)
    assert done.prepare({"item": "#2"}, ctx)["id"] == 2
    with pytest.raises(ToolError):
        done.prepare({"item": "#3"}, ctx)  # already done
    stored = json.loads((tmp_path / "todos.json").read_text(encoding="utf-8"))
    assert [t["done"] for t in stored] == [False, False, True]
