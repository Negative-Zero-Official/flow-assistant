from datetime import timedelta

from fermi import config as config_mod
from fermi.orchestrator import build_plan, decide_think, parse_tool_calls

from .conftest import NOW


def test_parse_tool_calls_handles_string_arguments():
    calls = parse_tool_calls([
        {"function": {"name": "set_timer", "arguments": {"duration": "5m"}}},
        {"function": {"name": "set_timer", "arguments": '{"duration": "10m"}'}},
    ])
    assert calls == [("set_timer", {"duration": "5m"}), ("set_timer", {"duration": "10m"})]


def test_build_plan_multiple_items(registry, ctx):
    plan = build_plan([("set_timer", {"duration": "10 minutes"}), ("calculate", {"expression": "2+2"})],
                      registry, ctx)
    assert [p.ready for p in plan] == [True, True]
    assert plan[0].requires_confirmation and not plan[1].requires_confirmation
    assert plan[0].description == "Set timer — 10 min, ends 4:15 PM today (Wed 2 Dec)"


def test_build_plan_flags_unknown_tools_and_empty_args(registry, ctx):
    plan = build_plan([("launch_rocket", {}), ("set_timer", {})], registry, ctx)
    assert "doesn't exist" in plan[0].error
    assert "incomplete call" in plan[1].error


def test_build_plan_choice(registry, ctx):
    ctx.scheduler.add("timer", NOW + timedelta(minutes=5), "tea")
    ctx.scheduler.add("timer", NOW + timedelta(minutes=9), "eggs")
    (item,) = build_plan([("cancel_scheduled", {"target": "timer"})], registry, ctx)
    assert not item.ready and len(item.choices) == 2 and item.error is None


def test_auto_confirm(registry, ctx):
    (item,) = build_plan([("set_timer", {"duration": "1m"})], registry, ctx, auto_confirm={"set_timer"})
    assert not item.requires_confirmation


def test_decide_think(cfg):
    assert not decide_think("timer 10 minutes", cfg)
    assert decide_think("set a timer for 10 minutes and open spotify", cfg)
    assert decide_think("what should I do about the thing from earlier, the long one we discussed", cfg)
    raw = dict(cfg.raw, model=dict(cfg.raw["model"], think="on"))
    assert decide_think("timer", config_mod.Config(raw, None))


def test_decide_think_per_request_override(cfg):
    long_multi = "set a timer for 10 minutes and open spotify"
    assert not decide_think(long_multi, cfg, "off")
    assert decide_think("timer", cfg, "on")
    assert decide_think(long_multi, cfg, "auto") and not decide_think("timer 5m", cfg, "auto")
    assert decide_think(long_multi, cfg, "bogus") == decide_think(long_multi, cfg)  # unknown -> config


def test_salvage_text_tool_call_answer():
    from fermi.orchestrator import salvage_text_tool_calls
    content = 'answer{text:<|"|>I can set alarms, timers {and} more.<|"|>}<tool_call|>'
    assert salvage_text_tool_calls(content, {"answer"}) == [
        {"function": {"name": "answer", "arguments": {"text": "I can set alarms, timers {and} more."}}}]


def test_salvage_text_tool_calls_multiple_and_types():
    from fermi.orchestrator import salvage_text_tool_calls
    content = ('<|tool_call>call:set_timer{duration:<|"|>5m<|"|>,label:"tea"}<tool_call|>'
               '<|tool_call>call:set_volume{level:30,mute:false}<tool_call|>')
    calls = parse_tool_calls(salvage_text_tool_calls(content, {"set_timer", "set_volume"}))
    assert calls == [("set_timer", {"duration": "5m", "label": "tea"}),
                     ("set_volume", {"level": 30, "mute": False})]


def test_salvage_ignores_prose_and_unknown_tools():
    from fermi.orchestrator import salvage_text_tool_calls
    assert salvage_text_tool_calls("Sure! answer{text:<|\"|>hi<|\"|>}", {"answer"}) == []
    assert salvage_text_tool_calls('launch{x:1}', {"answer"}) == []
    assert salvage_text_tool_calls("Use {braces} like this.", {"answer"}) == []


def test_strip_special_tokens():
    from fermi.orchestrator import strip_special_tokens
    assert strip_special_tokens('Hello <|"|>world<|"|><tool_call|>') == 'Hello "world"'
