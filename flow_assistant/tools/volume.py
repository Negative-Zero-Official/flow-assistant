"""set_volume, change_volume, mute, unmute."""

from ..win import audio
from .base import Tool, ToolContext, ToolError


def _current() -> str:
    try:
        level, muted = audio.get_volume()
        return f"now {level}%{', muted' if muted else ''}"
    except Exception:
        return "current level unknown"


class SetVolume(Tool):
    name = "set_volume"
    description = "Set the system volume to a level from 0 to 100."
    parameters = {
        "type": "object",
        "properties": {"level": {"type": "integer", "description": "0-100"}},
        "required": ["level"],
    }

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        if not 0 <= args["level"] <= 100:
            raise ToolError("volume must be between 0 and 100")
        return args

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return f"Set volume to {args['level']}% ({_current()})"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        return f"Volume {audio.set_volume(args['level'])}%"


class ChangeVolume(Tool):
    name = "change_volume"
    description = "Raise or lower the system volume by a number of percentage points (negative to lower)."
    parameters = {
        "type": "object",
        "properties": {"delta": {"type": "integer", "description": "e.g. 10 or -10"}},
        "required": ["delta"],
    }

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        if not -100 <= args["delta"] <= 100 or args["delta"] == 0:
            raise ToolError("change must be between -100 and 100 and not zero")
        return args

    def describe(self, args: dict, ctx: ToolContext) -> str:
        d = args["delta"]
        return f"{'Raise' if d > 0 else 'Lower'} volume by {abs(d)} ({_current()})"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        level, _ = audio.get_volume()
        return f"Volume {audio.set_volume(level + args['delta'])}%"


class Mute(Tool):
    name = "mute"
    description = "Mute the system audio."

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return "Mute audio"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        audio.set_mute(True)
        return "Muted"


class Unmute(Tool):
    name = "unmute"
    description = "Unmute the system audio."

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return "Unmute audio"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        audio.set_mute(False)
        return "Unmuted"


TOOLS = [SetVolume(), ChangeVolume(), Mute(), Unmute()]
