import webbrowser
from urllib.parse import quote_plus

from .base import Tool, ToolContext

ENGINES = {
    "google": ("Google", "https://www.google.com/search?q={}"),
    "duckduckgo": ("DuckDuckGo", "https://duckduckgo.com/?q={}"),
    "bing": ("Bing", "https://www.bing.com/search?q={}"),
    "youtube": ("YouTube", "https://www.youtube.com/results?search_query={}"),
    "wikipedia": ("Wikipedia", "https://en.wikipedia.org/w/index.php?search={}"),
    "github": ("GitHub", "https://github.com/search?q={}"),
}


class WebSearch(Tool):
    name = "web_search"
    description = "Search the web in the browser. Use for facts, news, prices, or anything you're unsure of."
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "engine": {"type": "string", "enum": list(ENGINES), "description": "Optional; default google."},
        },
        "required": ["query"],
    }

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        default = str(ctx.config.get("web", "default_engine", "google")).lower()
        engine = args.get("engine") or (default if default in ENGINES else "google")
        name, template = ENGINES[engine]
        return {**args, "engine": engine, "url": template.format(quote_plus(args["query"])), "engine_name": name}

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return f"Search {args['engine_name']} for “{args['query']}”"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        webbrowser.open(args["url"])
        return f"Searched {args['engine_name']} for “{args['query']}”"


TOOL = WebSearch()
