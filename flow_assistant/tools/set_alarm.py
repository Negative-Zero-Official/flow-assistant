from datetime import datetime

from .. import timeparse
from ._common import resolve_time
from .base import Tool, ToolContext


class SetAlarm(Tool):
    name = "set_alarm"
    description = "Set an alarm that rings at a clock time."
    parameters = {
        "type": "object",
        "properties": {
            "time": {"type": "string", "description": "When, as the user said it, e.g. '6:30 AM', 'tomorrow at 9'."},
            "label": {"type": "string", "description": "Optional short name."},
        },
        "required": ["time"],
    }

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        return {**args, "at": resolve_time(args["time"], ctx.now, prefer_morning=True).isoformat()}

    def describe(self, args: dict, ctx: ToolContext) -> str:
        at = datetime.fromisoformat(args["at"])
        label = f" — “{args['label']}”" if args.get("label") else ""
        return f"Set alarm — {timeparse.format_clock(at, ctx.now)}{label}"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        item = ctx.scheduler.add("alarm", datetime.fromisoformat(args["at"]), args.get("label", ""))
        return f"Alarm set for {timeparse.format_short_clock(item.fire_at)}"


TOOL = SetAlarm()
