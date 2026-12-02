"""todo_add, todo_list, todo_done. Stored as JSON (path in config)."""

import json
import os
import re
import threading
from pathlib import Path

from rapidfuzz import fuzz

from .. import timeparse
from .base import Tool, ToolChoice, ToolContext, ToolError

_lock = threading.Lock()


def _path(ctx: ToolContext) -> Path:
    return ctx.config.expand_path("paths", "todos")


def load(ctx: ToolContext) -> list[dict]:
    try:
        return json.loads(_path(ctx).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []


def save(ctx: ToolContext, todos: list[dict]) -> None:
    path = _path(ctx)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(todos, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def open_items(ctx: ToolContext) -> list[dict]:
    return [t for t in load(ctx) if not t.get("done")]


class TodoAdd(Tool):
    name = "todo_add"
    description = "Add an item to the to-do list."
    parameters = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return f"Add to-do: “{args['text']}”"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        with _lock:
            todos = load(ctx)
            new_id = max((t["id"] for t in todos), default=0) + 1
            todos.append({"id": new_id, "text": " ".join(args["text"].split()), "done": False,
                          "created": timeparse.now().isoformat(timespec="seconds")})
            save(ctx, todos)
        return f"To-do #{new_id} added"


class TodoList(Tool):
    name = "todo_list"
    description = "Show the open to-do items."
    requires_confirmation = False

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return "Show to-do list"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        items = open_items(ctx)
        if not items:
            return "Nothing on the to-do list."
        return "\n".join(f"#{t['id']} {t['text']}" for t in items)


class TodoDone(Tool):
    name = "todo_done"
    description = "Mark a to-do item as done."
    parameters = {
        "type": "object",
        "properties": {"item": {"type": "string", "description": "Its #number or some words from it."}},
        "required": ["item"],
    }

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        items = open_items(ctx)
        if not items:
            raise ToolError("the to-do list is empty")
        q = args["item"].strip().lower()
        m = re.fullmatch(r"#?(\d+)", q)
        if m:
            match = [t for t in items if t["id"] == int(m.group(1))]
            if not match:
                raise ToolError(f"no open to-do #{m.group(1)}")
            return {"item": args["item"], "id": match[0]["id"], "text": match[0]["text"]}
        scored = sorted(((fuzz.WRatio(q, t["text"].lower()), t) for t in items), key=lambda s: -s[0])
        best = scored[0][0]
        if best < 60:
            raise ToolError(f"no to-do matches “{args['item']}”")
        top = [t for s, t in scored if s >= best - 8]
        if len(top) == 1:
            return {"item": args["item"], "id": top[0]["id"], "text": top[0]["text"]}
        raise ToolChoice("Which to-do is done?", [(f"#{t['id']} {t['text']}",
                                                 {"item": args["item"], "id": t["id"], "text": t["text"]})
                                                for t in top[:9]])

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return f"Mark done: #{args['id']} “{args['text']}”"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        with _lock:
            todos = load(ctx)
            for t in todos:
                if t["id"] == args["id"]:
                    t["done"] = True
                    t["done_at"] = timeparse.now().isoformat(timespec="seconds")
                    save(ctx, todos)
                    return f"Done: {t['text']}"
        raise RuntimeError(f"to-do #{args['id']} no longer exists")


TOOLS = [TodoAdd(), TodoList(), TodoDone()]
