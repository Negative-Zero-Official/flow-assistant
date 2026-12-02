import re

from rapidfuzz import fuzz

from .. import timeparse
from ..scheduler import Item
from ._common import KIND_NAMES, describe_item
from .base import Tool, ToolChoice, ToolContext, ToolError

_KIND_WORDS = {"timer": "timer", "timers": "timer", "alarm": "alarm", "alarms": "alarm",
               "reminder": "reminder", "reminders": "reminder"}
_STOP = {"the", "my", "a", "an", "for", "at", "called", "named", "one", "that", "cancel", "delete", "remove",
         "stop", "please", "set", "scheduled", "of"}


class CancelScheduled(Tool):
    name = "cancel_scheduled"
    description = "Cancel a pending alarm, timer or reminder."
    parameters = {
        "type": "object",
        "properties": {
            "target": {"type": "string",
                       "description": "Which one: its #id, or a description like 'tea timer', '6:30 alarm', 'all'."},
        },
        "required": ["target"],
    }

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        pending = ctx.scheduler.pending()
        if not pending:
            raise ToolError("nothing is scheduled")
        target = args["target"].lower().strip()
        words = re.findall(r"[#\w:.]+", target)

        m = re.fullmatch(r"#?(\d+)", target)
        if m:
            ids = [i for i in pending if i.id == int(m.group(1))]
            if not ids:
                raise ToolError(f"no pending item #{m.group(1)}")
            return self._args(ids, ctx)

        kinds = {_KIND_WORDS[w] for w in words if w in _KIND_WORDS}
        candidates = [i for i in pending if not kinds or i.kind in kinds]
        if not candidates:
            raise ToolError(f"no pending {' or '.join(sorted(kinds))}")
        rest = [w for w in words if w not in _KIND_WORDS and w not in _STOP]

        if {"all", "everything", "every"} & set(rest):
            return self._args(candidates, ctx)

        if rest:
            scored = self._score(candidates, " ".join(rest), ctx)
            best = scored[0][0] if scored else 0
            if best < 60:
                raise ToolError(f"nothing scheduled matches “{args['target']}”")
            top = [item for score, item in scored if score >= best - 10]
            candidates = top

        if len(candidates) == 1:
            return self._args(candidates, ctx)
        raise ToolChoice(
            "Which one should be cancelled?",
            [(describe_item(i, ctx.now), self._args([i], ctx)) for i in candidates[:9]],
        )

    @staticmethod
    def _score(items: list[Item], query: str, ctx: ToolContext) -> list[tuple[float, Item]]:
        when = None
        try:
            when = timeparse.parse_when(query, ctx.now)
        except timeparse.TimeParseError:
            pass
        scored = []
        for item in items:
            score = fuzz.WRatio(query, item.label.lower()) if item.label else 0
            local = item.fire_at.astimezone(ctx.now.tzinfo)
            if when is not None and (local.hour, local.minute) == (when.hour, when.minute):
                score = max(score, 95)
            clock = local.strftime("%I:%M %p").lstrip("0").lower()
            score = max(score, fuzz.partial_ratio(query, clock) if any(c.isdigit() for c in query) else 0)
            scored.append((score, item))
        scored.sort(key=lambda s: -s[0])
        return scored

    @staticmethod
    def _args(items: list[Item], ctx: ToolContext) -> dict:
        if len(items) == 1:
            summary = describe_item(items[0], ctx.now, with_id=False)
        else:
            kinds = {i.kind for i in items}
            noun = KIND_NAMES[next(iter(kinds))].lower() + "s" if len(kinds) == 1 else "scheduled items"
            summary = f"all {len(items)} {noun}"
        return {"ids": [i.id for i in items], "summary": summary}

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return f"Cancel {args['summary']}"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        done = [i for i in args["ids"] if ctx.scheduler.cancel(i)]
        if not done:
            return "Nothing cancelled (already finished?)"
        return f"Cancelled {args['summary'].split(' — ')[0]}"


TOOL = CancelScheduled()
