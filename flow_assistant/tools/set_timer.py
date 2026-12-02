from datetime import timedelta

from .. import timeparse
from .base import Tool, ToolContext, ToolError

MAX_DURATION = timedelta(days=7)


class SetTimer(Tool):
    name = "set_timer"
    description = "Start a countdown timer that rings when it ends."
    parameters = {
        "type": "object",
        "properties": {
            "duration": {"type": "string", "description": "Length as the user said it, e.g. '10 minutes', '1h30m'."},
            "label": {"type": "string", "description": "Optional short name, e.g. 'pasta'."},
        },
        "required": ["duration"],
    }

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        try:
            td = timeparse.parse_duration(args["duration"])
        except timeparse.TimeParseError as exc:
            raise ToolError(str(exc)) from exc
        if td < timedelta(seconds=1):
            raise ToolError("timer must be at least 1 second")
        if td > MAX_DURATION:
            raise ToolError("timers are limited to 7 days; use an alarm instead")
        return {**args, "seconds": int(td.total_seconds())}

    def describe(self, args: dict, ctx: ToolContext) -> str:
        td = timedelta(seconds=args["seconds"])
        ends = timeparse.format_clock(ctx.now + td, ctx.now)
        label = f" — “{args['label']}”" if args.get("label") else ""
        return f"Set timer — {timeparse.format_duration(td)}, ends {ends}{label}"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        if ctx.scheduler is None:
            raise RuntimeError("scheduler unavailable")
        td = timedelta(seconds=args["seconds"])
        # Start counting from confirmation time, not preview time.
        item = ctx.scheduler.add("timer", timeparse.now() + td, args.get("label", ""))
        label = f" ({item.label})" if item.label else ""
        return f"Timer set{label}: {timeparse.format_duration(td)}, ends {timeparse.format_short_clock(item.fire_at)}"


TOOL = SetTimer()
