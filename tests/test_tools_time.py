from datetime import timedelta

import pytest

from flow_assistant.tools import ToolChoice, ToolError

from .conftest import NOW


def test_set_alarm(registry, ctx):
    tool = registry.get("set_alarm")
    args = tool.prepare({"time": "6:30 AM", "label": "gym"}, ctx)
    assert tool.describe(args, ctx) == "Set alarm — 6:30 AM tomorrow (Thu 3 Dec) — “gym”"
    assert tool.requires_confirmation


@pytest.mark.parametrize("raw", [{}, {"time": "whenever"}, {"time": "today at 9am"}])
def test_set_alarm_invalid(registry, ctx, raw):
    with pytest.raises(ToolError):
        registry.get("set_alarm").prepare(raw, ctx)


def test_set_reminder(registry, ctx):
    tool = registry.get("set_reminder")
    args = tool.prepare({"time": "at 5", "text": "call home"}, ctx)
    assert tool.describe(args, ctx) == "Remind you “call home” — 5:00 PM today (Wed 2 Dec)"
    with pytest.raises(ToolError):
        tool.prepare({"time": "at 5"}, ctx)


def test_list_scheduled_is_read_only(registry, ctx):
    tool = registry.get("list_scheduled")
    assert not tool.requires_confirmation
    assert tool.execute({}, ctx) == "Nothing scheduled."
    ctx.scheduler.add("timer", NOW + timedelta(minutes=10), "tea")
    assert "Timer “tea” — ends 4:15 PM today (Wed 2 Dec) (in 10 min)" in tool.execute({}, ctx)


@pytest.fixture
def populated(ctx):
    s = ctx.scheduler
    tea = s.add("timer", NOW + timedelta(minutes=10), "tea")
    pasta = s.add("timer", NOW + timedelta(minutes=12), "pasta")
    alarm = s.add("alarm", NOW.replace(hour=18, minute=30), "")
    gym = s.add("alarm", NOW + timedelta(days=1), "gym")
    return {"tea": tea, "pasta": pasta, "alarm": alarm, "gym": gym}


def test_cancel_by_label(registry, ctx, populated):
    tool = registry.get("cancel_scheduled")
    args = tool.prepare({"target": "the tea timer"}, ctx)
    assert args["ids"] == [populated["tea"].id]
    assert tool.describe(args, ctx).startswith("Cancel Timer “tea” — ends 4:15 PM")


def test_cancel_by_time_and_id(registry, ctx, populated):
    tool = registry.get("cancel_scheduled")
    assert tool.prepare({"target": "6:30 alarm"}, ctx)["ids"] == [populated["alarm"].id]
    assert tool.prepare({"target": f"#{populated['gym'].id}"}, ctx)["ids"] == [populated["gym"].id]


def test_cancel_ambiguous_offers_choices(registry, ctx, populated):
    tool = registry.get("cancel_scheduled")
    with pytest.raises(ToolChoice) as exc:
        tool.prepare({"target": "timer"}, ctx)
    labels = [label for label, _ in exc.value.options]
    assert len(labels) == 2 and "tea" in labels[0] and "pasta" in labels[1]
    assert exc.value.options[1][1]["ids"] == [populated["pasta"].id]


def test_cancel_all_of_kind(registry, ctx, populated):
    tool = registry.get("cancel_scheduled")
    args = tool.prepare({"target": "all alarms"}, ctx)
    assert sorted(args["ids"]) == sorted([populated["alarm"].id, populated["gym"].id])
    assert tool.describe(args, ctx) == "Cancel all 2 alarms"
    assert tool.execute(args, ctx) == "Cancelled all 2 alarms"
    assert {i.kind for i in ctx.scheduler.pending()} == {"timer"}


def test_cancel_no_match(registry, ctx, populated):
    with pytest.raises(ToolError):
        registry.get("cancel_scheduled").prepare({"target": "laundry reminder"}, ctx)


def test_cancel_nothing_scheduled(registry, ctx):
    with pytest.raises(ToolError, match="nothing is scheduled"):
        registry.get("cancel_scheduled").prepare({"target": "timer"}, ctx)
