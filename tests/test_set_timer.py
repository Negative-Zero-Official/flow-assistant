from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

from flow_assistant import config, timeparse
from flow_assistant.scheduler import Item
from flow_assistant.tools import ToolContext, ToolError, load_registry


@pytest.fixture
def ctx():
    now = datetime(2026, 12, 2, 16, 5, tzinfo=timeparse.local_tz())
    return ToolContext(now=now, config=config.load(create=False), scheduler=MagicMock())


@pytest.fixture
def tool():
    return load_registry().get("set_timer")


def test_registry_has_set_timer(tool):
    assert tool is not None
    assert tool.requires_confirmation
    schema = tool.schema()
    assert schema["function"]["name"] == "set_timer"
    assert schema["function"]["parameters"]["required"] == ["duration"]


def test_describe_resolves_end_time(tool, ctx):
    args = tool.prepare({"duration": "12 minutes", "label": "pasta"}, ctx)
    assert args["seconds"] == 720
    assert tool.describe(args, ctx) == "Set timer — 12 min, ends 4:17 PM today (Wed 2 Dec) — “pasta”"


def test_describe_without_label(tool, ctx):
    args = tool.prepare({"duration": "1h"}, ctx)
    assert tool.describe(args, ctx) == "Set timer — 1 hr, ends 5:05 PM today (Wed 2 Dec)"


@pytest.mark.parametrize("raw", [{}, {"duration": ""}, {"duration": "soon"}, {"duration": "30 days"}, None])
def test_invalid_args(tool, ctx, raw):
    with pytest.raises(ToolError):
        tool.prepare(raw, ctx)


def test_ignores_extra_args_and_coerces_numbers(tool, ctx):
    args = tool.prepare({"duration": 10, "volume": 5}, ctx)
    assert args == {"duration": "10", "seconds": 600}


def test_execute_schedules(tool, ctx):
    fire_at = timeparse.now() + timedelta(minutes=10)
    ctx.scheduler.add.return_value = Item(1, "timer", fire_at, "tea", timeparse.now(), "pending")
    args = tool.prepare({"duration": "10m", "label": "tea"}, ctx)
    msg = tool.execute(args, ctx)
    kind, when, label = ctx.scheduler.add.call_args.args
    assert kind == "timer" and label == "tea"
    assert abs((when - timeparse.now()) - timedelta(minutes=10)) < timedelta(seconds=5)
    assert msg.startswith("Timer set (tea): 10 min, ends ")
