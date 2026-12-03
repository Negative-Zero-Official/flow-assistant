from .base import Tool, ToolContext


class Answer(Tool):
    name = "answer"
    description = ("Reply to the user with a short answer, for questions, explanations or unit conversions. "
                   "Not for arithmetic (use calculate) or facts you're unsure of (use web_search).")
    parameters = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
    requires_confirmation = False
    shows_answer = True

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return "Answer"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        return args["text"]


TOOL = Answer()
