import re
import webbrowser
from urllib.parse import urlsplit

from .base import Tool, ToolContext, ToolError

_DOMAINISH = re.compile(r"^[\w-]+(\.[\w-]+)+(:\d+)?(/\S*)?$")


def normalize_url(raw: str) -> str:
    url = raw.strip().strip("<>\"'")
    if " " in url:
        raise ToolError("that doesn't look like a web address")
    if not re.match(r"^[a-z][a-z0-9+.-]*://", url, re.IGNORECASE):
        if not _DOMAINISH.match(url):
            raise ToolError(f"“{raw}” isn't a web address")
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise ToolError("only http and https links can be opened")
    return url


class OpenUrl(Tool):
    name = "open_url"
    description = "Open a web address in the default browser."
    parameters = {
        "type": "object",
        "properties": {"url": {"type": "string", "description": "e.g. 'github.com' or a full https:// link."}},
        "required": ["url"],
    }

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        return {"url": normalize_url(args["url"])}

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return f"Open {args['url']}"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        webbrowser.open(args["url"])
        return f"Opened {urlsplit(args['url']).netloc}"


TOOL = OpenUrl()
