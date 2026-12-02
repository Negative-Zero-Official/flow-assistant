"""Tool registry: auto-discovers every module in this package that defines TOOL or TOOLS."""

import importlib
import logging
import pkgutil

from .base import Tool, ToolChoice, ToolContext, ToolError

log = logging.getLogger(__name__)

__all__ = ["Tool", "ToolChoice", "ToolContext", "ToolError", "Registry", "load_registry"]


class Registry:
    def __init__(self, tools: list[Tool]):
        self._tools = {t.name: t for t in tools}

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> set[str]:
        return set(self._tools)

    def schemas(self) -> list[dict]:
        return [t.schema() for t in self._tools.values()]

    def __iter__(self):
        return iter(self._tools.values())

    def __len__(self) -> int:
        return len(self._tools)


def load_registry() -> Registry:
    tools: list[Tool] = []
    for mod_info in pkgutil.iter_modules(__path__):
        if mod_info.name.startswith("_") or mod_info.name == "base":
            continue
        try:
            module = importlib.import_module(f"{__name__}.{mod_info.name}")
        except Exception:
            log.exception("Failed to load tool module %s", mod_info.name)
            continue
        found = list(getattr(module, "TOOLS", []))
        if hasattr(module, "TOOL"):
            found.append(module.TOOL)
        for tool in found:
            if not isinstance(tool, Tool):
                log.error("%s exports a non-Tool object %r", mod_info.name, tool)
                continue
            tools.append(tool)
    names = [t.name for t in tools]
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        raise RuntimeError(f"Duplicate tool names: {dupes}")
    log.info("Loaded %d tools: %s", len(tools), ", ".join(sorted(names)))
    return Registry(tools)
