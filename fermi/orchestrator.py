"""Request pipeline: query -> (fast path | model) -> plan preview -> confirm -> execute -> toast.

Qt-agnostic: progress is reported through an `emit(event, payload)` callback, which the app routes to
the panel through a queued Qt signal. The panel answers through confirm()/cancel()/reply()/pick().
"""

import itertools
import json
import logging
import queue
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import fastpath, prompts, timeparse
from .config import Config
from .llm import Cancelled, OllamaClient, OllamaError
from .notify import Notifier
from .scheduler import Scheduler
from .tools import Registry, ToolChoice, ToolContext, ToolError

log = logging.getLogger(__name__)

Emit = Callable[[str, dict], None]


@dataclass
class PlanItem:
    tool: str
    raw_args: Any
    args: dict | None = None
    description: str = ""
    error: str | None = None
    requires_confirmation: bool = True
    choice_prompt: str | None = None
    choices: list[tuple[str, dict]] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return self.error is None and not self.choices

    def to_payload(self) -> dict:
        return {"tool": self.tool, "description": self.description, "error": self.error,
                "choice_prompt": self.choice_prompt, "choices": [label for label, _ in self.choices]}


@dataclass
class Request:
    id: int
    query: str
    model: str | None = None  # per-request overrides (from the Flow plugin's settings); None = config
    think: str | None = None  # "auto" | "on" | "off"
    decisions: "queue.Queue[tuple[str, Any]]" = field(default_factory=queue.Queue)
    cancelled: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None


# A reply with no tool call that contains a question is treated as a clarifying question (reply box shown).
# Small models often end with "Please let me know…" after the question, so don't require a trailing "?".
_QUESTION_RE = re.compile(r"\?")


THINK_MODES = ("auto", "on", "off")


def decide_think(query: str, config: Config, mode: str | None = None) -> bool:
    mode = mode if mode in THINK_MODES else config.think
    if mode != "auto":
        return mode == "on"
    words = len(query.split())
    if words > int(config.get("think_auto", "max_words_without_thinking", 12)):
        return True
    padded = f" {query.lower()} "
    return any(t in padded for t in config.get("think_auto", "triggers", []))


def parse_tool_calls(tool_calls: list[dict]) -> list[tuple[str, Any]]:
    out = []
    for call in tool_calls:
        fn = call.get("function", call)
        raw = fn.get("arguments", {})
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                pass
        out.append((fn.get("name", ""), raw))
    return out


# Some models (nemotron-3.5-bolt, Gemma-style templates) sometimes write their native tool-call syntax
# into the content instead of Ollama parsing it into tool_calls, e.g.
#   <|tool_call>call:answer{text:<|"|>Hello<|"|>}<tool_call|>
# often with the opening token and/or the "call:" prefix missing. Strings are wrapped in <|"|>, keys are bare.
_CALL_HEAD_RE = re.compile(r"(?:call:)?([A-Za-z_]\w*)\s*\{")
_JSON_STR_RE = re.compile(r'"(?:[^"\\]|\\.)*"')
_SPECIAL_TOKEN_RE = re.compile(r"<\|?[a-z_]+\|>|<\|[a-z_]+\|?>")
_STR_DELIM = '<|"|>'


def _text_args_to_json(body: str) -> Any:
    """Convert `{key:<|"|>str<|"|>,n:5,flag:true}` (nesting allowed) into a Python value."""
    out, i = [], 0
    while i < len(body):
        if body.startswith(_STR_DELIM, i):
            end = body.find(_STR_DELIM, i + len(_STR_DELIM))
            if end < 0:
                raise ValueError("unterminated string")
            out.append(json.dumps(body[i + len(_STR_DELIM):end], ensure_ascii=False))
            i = end + len(_STR_DELIM)
        elif body[i] == '"':  # an ordinary JSON string: copy it through untouched
            m = _JSON_STR_RE.match(body, i)
            if not m:
                raise ValueError("unterminated string")
            out.append(m.group())
            i = m.end()
        else:
            m = re.compile(r"([A-Za-z_]\w*)(\s*:)").match(body, i)
            if m and (not out or out[-1].rstrip().endswith(("{", ","))):  # a bare key
                out.append(json.dumps(m.group(1)) + m.group(2))
                i = m.end()
            else:
                out.append(body[i])
                i += 1
    return json.loads("".join(out))


def salvage_text_tool_calls(content: str, known: set[str]) -> list[dict]:
    """Recover tool calls a model wrote as text. Returns [] unless the whole reply is such calls."""
    if not content or "{" not in content:
        return []
    text = _SPECIAL_TOKEN_RE.sub(" ", content)
    calls, i = [], 0
    while True:
        while i < len(text) and (text[i].isspace() or text[i] in ",;"):
            i += 1
        if i >= len(text):
            break
        m = _CALL_HEAD_RE.match(text, i)
        if not m or m.group(1) not in known:
            return []  # prose, or an unknown name: don't guess
        end = _matching_brace(text, m.end() - 1)
        if end < 0:
            return []
        try:
            args = _text_args_to_json(text[m.end() - 1:end + 1])
        except ValueError:
            return []
        if not isinstance(args, dict):
            return []
        calls.append({"function": {"name": m.group(1), "arguments": args}})
        i = end + 1
    return calls


def _matching_brace(text: str, start: int) -> int:
    depth, i = 0, start
    while i < len(text):
        if text.startswith(_STR_DELIM, i):
            close = text.find(_STR_DELIM, i + len(_STR_DELIM))
            if close < 0:
                return -1
            i = close + len(_STR_DELIM)
            continue
        if text[i] == '"':
            m = _JSON_STR_RE.match(text, i)
            if not m:
                return -1
            i = m.end()
            continue
        if text[i] in "{[":
            depth += 1
        elif text[i] in "}]":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def strip_special_tokens(content: str) -> str:
    return _SPECIAL_TOKEN_RE.sub("", content.replace(_STR_DELIM, '"'))


def build_plan(calls: list[tuple[str, Any]], registry: Registry, ctx: ToolContext,
               auto_confirm: set[str] = frozenset()) -> list[PlanItem]:
    plan = []
    for name, raw in calls:
        tool = registry.get(name)
        item = PlanItem(tool=name, raw_args=raw)
        if tool is None:
            item.error = f"The model asked for a tool that doesn't exist: {name or '(none)'}"
            item.description = f"Unknown action “{name}”"
        else:
            item.requires_confirmation = tool.requires_confirmation and name not in auto_confirm
            try:
                item.args = tool.prepare(raw, ctx)
                item.description = tool.describe(item.args, ctx)
            except ToolChoice as choice:
                item.choice_prompt = choice.prompt
                item.choices = choice.options
                item.description = choice.prompt
            except ToolError as exc:
                item.error = f"{name}: {exc}"
                item.description = f"{name.replace('_', ' ').capitalize()} — couldn't use the arguments"
                if not raw:
                    item.error = f"{name}: the model returned an incomplete call (no arguments)"
        plan.append(item)
    return plan


class Orchestrator:
    def __init__(self, config: Config, registry: Registry, llm: OllamaClient,
                 scheduler: Scheduler, notifier: Notifier, emit: Emit):
        self.config = config
        self.registry = registry
        self.llm = llm
        self.scheduler = scheduler
        self.notifier = notifier
        self._emit_raw = emit
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._current: Request | None = None

    # ---- called from the HTTP server thread --------------------------------------
    def submit(self, query: str, model: str | None = None, think: str | None = None) -> int:
        query = query.strip()
        with self._lock:
            previous = self._current
            req = Request(next(self._ids), query, model=model or None,
                          think=think if think in THINK_MODES else None)
            self._current = req
        if previous is not None:
            self._abort(previous, reason="superseded")
        req.thread = threading.Thread(target=self._run, args=(req, previous), name=f"request-{req.id}", daemon=True)
        req.thread.start()
        return req.id

    def preview(self, query: str) -> str | None:
        match = fastpath.match(query, self._ctx(), self.registry)
        return match.summary if match else None

    # ---- called from the GUI thread ----------------------------------------------
    def confirm(self, req_id: int) -> None:
        self._decide(req_id, "confirm")

    def reply(self, req_id: int, text: str) -> None:
        self._decide(req_id, "reply", text)

    def pick(self, req_id: int, index: int) -> None:
        self._decide(req_id, "pick", index)

    def cancel(self, req_id: int | None = None) -> None:
        with self._lock:
            req = self._current
        if req is not None and (req_id is None or req.id == req_id):
            self._abort(req, reason="user")

    # ---- internals -------------------------------------------------------------
    def _decide(self, req_id: int, kind: str, value: Any = None) -> None:
        with self._lock:
            req = self._current
        if req is not None and req.id == req_id:
            req.decisions.put((kind, value))

    def _abort(self, req: Request, reason: str) -> None:
        if req.cancelled.is_set():
            return
        req.cancelled.set()
        req.decisions.put(("cancel", reason))
        self.llm.cancel()

    def _emit(self, req: Request, event: str, **payload) -> None:
        if req.cancelled.is_set() and event != "close":
            return
        payload["request_id"] = req.id
        self._emit_raw(event, payload)

    def _status(self, req: Request, text: str, kind: str = "busy") -> None:
        self._emit(req, "status", text=text, kind=kind)

    def _model(self, req: Request) -> str:
        return req.model or self.config.model

    def _ctx(self) -> ToolContext:
        return ToolContext(now=timeparse.now(), config=self.config, scheduler=self.scheduler, notifier=self.notifier)

    def _finish(self, req: Request) -> None:
        with self._lock:
            if self._current is req:
                self._current = None

    @staticmethod
    def _wait(req: Request, timeout: float | None = None) -> tuple[str, Any]:
        try:
            return req.decisions.get(timeout=timeout)
        except queue.Empty:
            return "timeout", None

    # ---- the pipeline ------------------------------------------------------------
    def _run(self, req: Request, previous: Request | None) -> None:
        if previous is not None and previous.thread is not None:
            previous.thread.join(timeout=5)
        t0 = time.perf_counter()
        log.info("request #%d query=%r", req.id, req.query)
        self._emit(req, "start", query=req.query)
        try:
            ctx = self._ctx()
            fast = fastpath.match(req.query, ctx, self.registry)
            if fast is not None:
                log.info("request #%d fast path: %s", req.id, fast.summary)
                plan = build_plan(fast.calls, self.registry, ctx, self.config.auto_confirm)
                self._handle_plan(req, plan, raw_json=json.dumps(fast.calls, indent=2, ensure_ascii=False),
                                  source="fast path (no model)")
                return

            think = decide_think(req.query, self.config, req.think)
            messages = [
                {"role": "system", "content": prompts.system_prompt(
                    ctx.now, timeparse.local_tz().key, self.registry.names())},
                {"role": "user", "content": req.query},
            ]
            while True:
                try:
                    content, tool_calls = self._model_turn(req, messages, think, t0)
                except OllamaError as exc:
                    if not exc.retryable:
                        raise
                    log.warning("request #%d retrying after: %s", req.id, exc)
                    content, tool_calls = self._model_turn(req, messages, think, t0)
                if not tool_calls and (salvaged := salvage_text_tool_calls(content, set(self.registry.names()))):
                    log.info("request #%d recovered %d tool call(s) written as text", req.id, len(salvaged))
                    tool_calls = salvaged
                if tool_calls:
                    calls = parse_tool_calls(tool_calls)
                    plan = build_plan(calls, self.registry, self._ctx(), self.config.auto_confirm)
                    raw = json.dumps([{"name": n, "arguments": a} for n, a in calls], indent=2, ensure_ascii=False)
                    self._handle_plan(req, plan, raw_json=raw, source=self._model(req))
                    return
                content = strip_special_tokens(content).strip()
                if not content:
                    self._status(req, "The model returned nothing. Try rephrasing.", "error")
                    self._wait(req)
                    return
                if _QUESTION_RE.search(content):
                    log.info("request #%d clarifying question: %r", req.id, content)
                    self._status(req, "Needs one more detail", "wait")
                    self._emit(req, "clarify", text=content)
                    kind, text = self._wait(req)
                    if kind != "reply" or not str(text).strip():
                        log.info("request #%d decision=%s", req.id, kind)
                        return
                    log.info("request #%d reply=%r", req.id, text)
                    messages += [{"role": "assistant", "content": content}, {"role": "user", "content": text}]
                    self._emit(req, "restart", query=text)
                    t0 = time.perf_counter()
                    continue
                log.info("request #%d plain answer: %r", req.id, content[:200])
                self._status(req, "No action taken", "done")
                self._emit(req, "answer", text=content, note="Written by the model, not checked")
                self._wait(req)
                return
        except Cancelled:
            log.info("request #%d cancelled during model stream", req.id)
        except OllamaError as exc:
            log.warning("request #%d ollama error: %s", req.id, exc)
            self._status(req, str(exc), "error")
            self._wait(req)
        except Exception as exc:
            log.exception("request #%d failed", req.id)
            self._status(req, f"Error: {exc}", "error")
            self._wait(req)
        finally:
            log.info("request #%d finished cancelled=%s wall=%.2fs", req.id, req.cancelled.is_set(),
                     time.perf_counter() - t0)
            self._emit(req, "close")
            self._finish(req)

    def _model_turn(self, req: Request, messages: list[dict], think: bool, t0: float) -> tuple[str, list[dict]]:
        model = self._model(req)
        cold = not self.llm.is_loaded(model)
        self._status(req, "Loading model into GPU…" if cold else ("Thinking…" if think else "Planning…"))
        log.info("request #%d model=%s think=%s cold=%s", req.id, model, think, cold)

        content, tool_calls = "", []
        t_first = t_think_start = t_think_end = None
        stats: dict = {}
        phase = None
        for ev in self.llm.chat_stream(
            model=model, messages=messages, tools=self.registry.schemas(), think=think,
            keep_alive=self.config.keep_alive, num_ctx=self.config.num_ctx,
        ):
            if req.cancelled.is_set():
                raise Cancelled()
            now = time.perf_counter()
            if t_first is None and ev.kind != "done":
                t_first = now
            if ev.kind == "thinking":
                if phase != "thinking":
                    phase = "thinking"
                    t_think_start = now
                    self._status(req, "Thinking…")
                self._emit(req, "thinking", text=ev.text)
            elif ev.kind in ("content", "tool_calls"):
                if phase == "thinking":
                    t_think_end = now
                if phase != "planning":
                    phase = "planning"
                    self._status(req, "Planning…")
                if ev.kind == "content":
                    content += ev.text
                    self._emit(req, "content", text=ev.text)
                else:
                    tool_calls.extend(ev.tool_calls)
            elif ev.kind == "done":
                stats = ev.stats
        total = time.perf_counter() - t0
        think_s = (t_think_end or time.perf_counter()) - t_think_start if t_think_start else 0.0
        load_s = stats.get("load_duration", 0) / 1e9
        log.info(
            "request #%d timings load=%.2fs think=%.2fs first_token=%.2fs total=%.2fs eval_tokens=%s",
            req.id, load_s, think_s, (t_first or time.perf_counter()) - t0, total, stats.get("eval_count"),
        )
        self._emit(req, "timings", load=load_s, think=think_s, total=total, cold=cold)
        log.info("request #%d tool_calls=%s content=%r", req.id,
                 json.dumps([c.get("function", c) for c in tool_calls], ensure_ascii=False), content[:300])
        return content, tool_calls

    def _emit_plan(self, req: Request, plan: list[PlanItem], raw_json: str, source: str) -> None:
        blocked = any(p.error for p in plan)
        pending_choice = next((p for p in plan if p.choices), None)
        needs_confirm = any(p.requires_confirmation for p in plan)
        self._emit(req, "plan", items=[p.to_payload() for p in plan], raw_json=raw_json, source=source,
                   needs_confirm=needs_confirm and not blocked and pending_choice is None,
                   blocked=blocked, choosing=pending_choice is not None and not blocked)

    def _handle_plan(self, req: Request, plan: list[PlanItem], raw_json: str, source: str) -> None:
        self._emit_plan(req, plan, raw_json, source)
        if any(p.error for p in plan):
            log.info("request #%d plan blocked: %s", req.id, [p.error for p in plan if p.error])
            self._status(req, "Can't run this as planned — see below. Rephrase and try again.", "error")
            self._wait(req)
            return

        # Let the user resolve ambiguous items (e.g. which timer to cancel) one at a time.
        while (item := next((p for p in plan if p.choices), None)) is not None:
            self._status(req, "Which one? Press its number", "wait")
            kind, value = self._wait(req)
            if kind != "pick":
                log.info("request #%d choice cancelled", req.id)
                return
            index = int(value)
            if not 0 <= index < len(item.choices):
                continue
            label, args = item.choices[index]
            log.info("request #%d picked %r for %s", req.id, label, item.tool)
            item.args, item.choices, item.choice_prompt = args, [], None
            item.description = self.registry.get(item.tool).describe(args, self._ctx())
            self._emit_plan(req, plan, raw_json, source)

        needs_confirm = any(p.requires_confirmation for p in plan)
        if needs_confirm:
            self._status(req, "Ready to run", "wait")
            kind, _ = self._wait(req)
            log.info("request #%d decision=%s", req.id, "confirmed" if kind == "confirm" else "cancelled")
            if kind != "confirm":
                return
            countdown = max((self.registry.get(p.tool).countdown_for(p.args) for p in plan), default=0)
            if countdown and not self._countdown(req, plan, countdown):
                return

        results, answers, failures = self._execute(req, plan)
        if failures:
            self._status(req, "Some actions failed", "error")
            self._emit(req, "result", lines=results + failures)
            self.notifier.error("Fermi: action failed", "\n".join(failures)[:250])
            self._wait(req)
            return
        shows_output = [p for p in plan if not p.requires_confirmation]
        if answers:
            self._status(req, "Done", "done")
            self._emit(req, "answer", text="\n\n".join(answers), note="Written by the model, not checked",
                       extra="\n".join(r for r in results if r not in answers))
            self._wait(req)
        elif shows_output:
            self._status(req, "Done", "done")
            self._emit(req, "result", lines=results)
            self._wait(req)
        else:
            self.notifier.info("Done", "\n".join(results)[:250])  # panel closes; the toast confirms

    def _countdown(self, req: Request, plan: list[PlanItem], seconds: int) -> bool:
        label = next(p.description for p in plan if self.registry.get(p.tool).countdown_for(p.args))
        log.info("request #%d countdown %ds for %s", req.id, seconds, label)
        self._emit(req, "countdown", seconds=seconds, label=label)
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            self._status(req, f"{label.split(' (')[0]} in {int(left) + 1}s", "wait")
            kind, _ = self._wait(req, timeout=min(1.0, left))
            if kind == "cancel":
                log.info("request #%d countdown cancelled", req.id)
                return False
            if kind == "confirm":  # Enter again = do it now
                break
        return True

    def _execute(self, req: Request, plan: list[PlanItem]) -> tuple[list[str], list[str], list[str]]:
        results, answers, failures = [], [], []
        ctx = self._ctx()
        for item in plan:
            tool = self.registry.get(item.tool)
            self._status(req, f"Running {item.tool}…")
            try:
                msg = tool.execute(item.args, ctx)
                log.info("request #%d executed %s -> %r", req.id, item.tool, msg[:300])
                results.append(msg)
                if tool.shows_answer:
                    answers.append(msg)
            except Exception as exc:
                log.exception("request #%d %s failed", req.id, item.tool)
                failures.append(f"{item.description}: failed ({exc})")
        return results, answers, failures
