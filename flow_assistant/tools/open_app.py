from ..win import apps
from .base import Tool, ToolChoice, ToolContext, ToolError

CONFIDENT = 88
POSSIBLE = 65


class OpenApp(Tool):
    name = "open_app"
    description = "Open an installed application by name."
    parameters = {
        "type": "object",
        "properties": {"name": {"type": "string", "description": "App name, e.g. 'Spotify', 'VS Code'."}},
        "required": ["name"],
    }

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        query = args["name"]
        aliases = {k.lower(): v for k, v in (ctx.config.raw.get("apps") or {}).items()}
        query = aliases.get(query.lower().strip(), query)
        matches = apps.index().match(query)
        if not matches or matches[0][0] < POSSIBLE:
            raise ToolError(f"no installed app matches “{args['name']}”")
        best_score, best = matches[0]
        runner_up = matches[1][0] if len(matches) > 1 else 0
        if best_score >= CONFIDENT and best_score - runner_up >= 4:
            return {"name": args["name"], "app": best.name, "app_id": best.app_id}
        options = [(a.name, {"name": args["name"], "app": a.name, "app_id": a.app_id})
                   for s, a in matches if s >= POSSIBLE]
        if len(options) == 1:
            return options[0][1]
        raise ToolChoice(f"Which app did you mean by “{args['name']}”?", options)

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return f"Open {args['app']}"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        apps.launch(apps.App(args["app"], args["app_id"]))
        return f"Opened {args['app']}"


TOOL = OpenApp()
