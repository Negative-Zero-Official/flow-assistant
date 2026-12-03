from ..win import clipboard
from .base import Tool, ToolContext


class CopyToClipboard(Tool):
    name = "copy_to_clipboard"
    description = "Copy text to the clipboard."
    parameters = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}

    def describe(self, args: dict, ctx: ToolContext) -> str:
        text = args["text"]
        shown = text if len(text) <= 80 else text[:77] + "…"
        return f"Copy to clipboard: “{shown}”"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        clipboard.set_text(args["text"])
        return "Copied to clipboard"


TOOL = CopyToClipboard()
