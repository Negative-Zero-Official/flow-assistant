from .. import timeparse
from .base import Tool, ToolContext


class NoteAdd(Tool):
    name = "note_add"
    description = "Append a quick note to the user's notes file."
    parameters = {
        "type": "object",
        "properties": {"text": {"type": "string", "description": "The note, in the user's words."}},
        "required": ["text"],
    }

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return f"Add note: “{args['text']}”"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        path = ctx.config.expand_path("paths", "notes")
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        stamp = timeparse.now().strftime("%Y-%m-%d %H:%M")
        text = " ".join(args["text"].split())
        with path.open("a", encoding="utf-8") as f:
            if new:
                f.write("# Notes\n\n")
            f.write(f"- {stamp} — {text}\n")
        return f"Note added to {path.name}"


TOOL = NoteAdd()
