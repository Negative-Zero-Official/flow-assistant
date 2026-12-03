"""Tool interface. Each tool is one module in this package that defines a module-level TOOL (or TOOLS list).

A tool provides:
  name, description, parameters (JSON schema) - what the model sees
  normalize(args, ctx) -> dict                 - validate + resolve (e.g. "in 10 minutes" -> datetime); raise ToolError
  describe(args, ctx) -> str                   - human-readable preview line using the normalized args
  execute(args, ctx) -> str                    - do it; return a short result message
  requires_confirmation                        - True for anything that changes state
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from ..config import Config
    from ..notify import Notifier
    from ..scheduler import Scheduler


class ToolError(ValueError):
    """Invalid or unresolvable arguments. The message is shown to the user."""


class ToolChoice(Exception):
    """Raised by normalize() when the arguments match several things; the panel lets the user pick.

    options: list of (label shown to the user, fully normalized args for that option).
    """

    def __init__(self, prompt: str, options: list[tuple[str, dict]]):
        super().__init__(prompt)
        self.prompt = prompt
        self.options = options


@dataclass
class ToolContext:
    now: datetime
    config: Config
    scheduler: Scheduler | None = None
    notifier: Notifier | None = None
    extras: dict[str, Any] = field(default_factory=dict)


_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


class Tool:
    name: ClassVar[str]
    description: ClassVar[str]
    parameters: ClassVar[dict] = {"type": "object", "properties": {}, "required": []}
    requires_confirmation: ClassVar[bool] = True
    countdown_seconds: ClassVar[int] = 0  # >0: after confirming, run a cancellable countdown first (power actions)
    shows_answer: ClassVar[bool] = False  # result is model-authored text (shown as an unverified answer)

    def countdown_for(self, args: dict) -> int:
        return self.countdown_seconds

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }

    def validate(self, args: Any) -> dict:
        """Generic JSON-schema-lite checks: object, required keys present/non-empty, basic types, enums."""
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise ToolError("arguments must be an object")
        props: dict = self.parameters.get("properties", {})
        out: dict = {}
        for key, value in args.items():
            if key not in props:
                continue  # ignore hallucinated extra arguments
            spec = props[key]
            expected = _TYPES.get(spec.get("type", "string"))
            if spec.get("type") == "integer" and isinstance(value, str) and value.strip().lstrip("-").isdigit():
                value = int(value)
            if spec.get("type") == "number" and isinstance(value, str):
                try:
                    value = float(value)
                except ValueError:
                    pass
            if spec.get("type") == "string" and isinstance(value, (int, float)) and not isinstance(value, bool):
                value = str(value)
            if expected and not isinstance(value, expected):
                raise ToolError(f"'{key}' should be a {spec.get('type')}")
            if isinstance(value, bool) and spec.get("type") in ("integer", "number"):
                raise ToolError(f"'{key}' should be a {spec.get('type')}")
            if "enum" in spec and value not in spec["enum"]:
                raise ToolError(f"'{key}' must be one of {', '.join(map(str, spec['enum']))}")
            if isinstance(value, str):
                value = value.strip()
                if value == "":
                    continue
            out[key] = value
        missing = [k for k in self.parameters.get("required", []) if k not in out]
        if missing:
            raise ToolError(f"missing {', '.join(missing)}")
        return out

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        return args

    def describe(self, args: dict, ctx: ToolContext) -> str:
        raise NotImplementedError

    def execute(self, args: dict, ctx: ToolContext) -> str:
        raise NotImplementedError

    def prepare(self, raw_args: Any, ctx: ToolContext) -> dict:
        return self.normalize(self.validate(raw_args), ctx)
