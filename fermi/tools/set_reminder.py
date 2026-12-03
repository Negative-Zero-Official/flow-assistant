from datetime import datetime

from .. import timeparse
from ._common import resolve_time
from .base import Tool, ToolContext


class SetReminder(Tool):
    name = "set_reminder"
    description = "Remind the user about something at a time."
    parameters = {
        "type": "object",
        "properties": {
            "time": {"type": "string", "description": "When, as the user said it, e.g. 'at 5', 'in 20 minutes'."},
            "text": {"type": "string", "description": "What to remind about, e.g. 'call home'."},
        },
        "required": ["time", "text"],
    }

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        return {**args, "at": resolve_time(args["time"], ctx.now).isoformat()}

    def describe(self, args: dict, ctx: ToolContext) -> str:
        at = datetime.fromisoformat(args["at"])
        return f"Remind you “{args['text']}” — {timeparse.format_clock(at, ctx.now)}"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        item = ctx.scheduler.add("reminder", datetime.fromisoformat(args["at"]), args["text"])
        return f"Reminder set for {timeparse.format_short_clock(item.fire_at)}: {item.label}"


TOOL = SetReminder()
