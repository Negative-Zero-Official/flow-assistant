from ._common import describe_item
from .base import Tool, ToolContext


class ListScheduled(Tool):
    name = "list_scheduled"
    description = "List pending alarms, timers and reminders."
    requires_confirmation = False

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return "List alarms, timers and reminders"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        items = ctx.scheduler.pending()
        if not items:
            return "Nothing scheduled."
        return "\n".join(describe_item(i, ctx.now) for i in items)


TOOL = ListScheduled()
