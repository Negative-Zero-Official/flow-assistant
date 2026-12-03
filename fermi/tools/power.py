import ctypes
import subprocess

from .base import Tool, ToolContext

_LABELS = {"lock": "Lock the screen", "sleep": "Put the PC to sleep", "restart": "Restart the PC",
           "shutdown": "Shut down the PC"}


class Power(Tool):
    name = "power"
    description = "Lock the screen, sleep, restart or shut down the PC."
    parameters = {
        "type": "object",
        "properties": {"action": {"type": "string", "enum": list(_LABELS)}},
        "required": ["action"],
    }
    countdown_seconds = 10

    def describe(self, args: dict, ctx: ToolContext) -> str:
        extra = " (unsaved work in open apps may be lost)" if args["action"] in ("restart", "shutdown") else ""
        return f"{_LABELS[args['action']]}{extra}"

    def countdown_for(self, args: dict) -> int:
        return 3 if args["action"] == "lock" else self.countdown_seconds

    def execute(self, args: dict, ctx: ToolContext) -> str:
        action = args["action"]
        if action == "lock":
            ctypes.windll.user32.LockWorkStation()
        elif action == "sleep":
            # SetSuspendState(hibernate=False, force=False, disable_wake=False)
            ctypes.windll.powrprof.SetSuspendState(False, False, False)
        else:
            flag = "/r" if action == "restart" else "/s"
            subprocess.run(["shutdown", flag, "/t", "0"], check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return _LABELS[action]


TOOL = Power()
