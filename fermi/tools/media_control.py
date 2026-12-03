import ctypes

from .base import Tool, ToolContext

_KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2}
_LABELS = {"play_pause": "Play/pause media", "next": "Next track", "previous": "Previous track", "stop": "Stop media"}
KEYEVENTF_KEYUP = 0x0002


def press_media_key(vk: int) -> None:
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


class MediaControl(Tool):
    name = "media_control"
    description = "Control media playback (any player) with the media keys."
    parameters = {
        "type": "object",
        "properties": {"action": {"type": "string", "enum": list(_KEYS)}},
        "required": ["action"],
    }

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return _LABELS[args["action"]]

    def execute(self, args: dict, ctx: ToolContext) -> str:
        press_media_key(_KEYS[args["action"]])
        return _LABELS[args["action"]]


TOOL = MediaControl()
