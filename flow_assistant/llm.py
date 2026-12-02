"""Minimal Ollama client: /api/ps, streaming /api/chat with tools and think, cancellation, unload."""

import json
import logging
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx

log = logging.getLogger(__name__)


class OllamaError(Exception):
    """Something the user should see in the panel status line.

    retryable: the request failed before any output was streamed and may succeed if sent again
    (e.g. HTTP 500 when Ollama can't parse the model's malformed tool-call output).
    """

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class Cancelled(Exception):
    pass


@dataclass
class StreamEvent:
    kind: str  # "thinking" | "content" | "tool_calls" | "done"
    text: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


class OllamaClient:
    def __init__(self, base_url: str, timeout: float = 180.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._lock = threading.Lock()
        self._active: httpx.Response | None = None
        self._cancel = threading.Event()

    # ---- read-only ------------------------------------------------------------
    def loaded_models(self) -> list[dict]:
        try:
            r = httpx.get(f"{self.base_url}/api/ps", timeout=3)
            r.raise_for_status()
            return r.json().get("models", [])
        except httpx.HTTPError as exc:
            raise OllamaError(self._describe_http_error(exc)) from exc

    def is_loaded(self, model: str) -> bool:
        return any(m.get("name") == model or m.get("model") == model for m in self.loaded_models())

    def model_details(self) -> list[dict]:
        """Installed models: [{"name", "size" (bytes), "parameter_size" e.g. "9.7B"}], largest first."""
        try:
            r = httpx.get(f"{self.base_url}/api/tags", timeout=3)
            r.raise_for_status()
            models = r.json().get("models", [])
        except httpx.HTTPError as exc:
            raise OllamaError(self._describe_http_error(exc)) from exc
        out = [{"name": m["name"], "size": m.get("size", 0),
                "parameter_size": (m.get("details") or {}).get("parameter_size", "")} for m in models]
        return sorted(out, key=lambda m: m["name"])

    def available_models(self) -> list[str]:
        try:
            r = httpx.get(f"{self.base_url}/api/tags", timeout=3)
            r.raise_for_status()
            return [m["name"] for m in r.json().get("models", [])]
        except httpx.HTTPError as exc:
            raise OllamaError(self._describe_http_error(exc)) from exc

    # ---- chat -----------------------------------------------------------------
    def chat_stream(
        self,
        *,
        model: str,
        messages: list[dict],
        tools: list[dict] | None,
        think: bool,
        keep_alive: int,
        num_ctx: int,
    ) -> Iterator[StreamEvent]:
        """Yield StreamEvents. Raises Cancelled if cancel() is called, OllamaError on failure."""
        body = {
            "model": model,
            "messages": messages,
            "stream": True,
            "think": think,
            "keep_alive": keep_alive,
            "options": {"num_ctx": num_ctx},
        }
        if tools:
            body["tools"] = tools
        self._cancel.clear()
        timeout = httpx.Timeout(self.timeout, connect=5)
        try:
            with httpx.stream("POST", f"{self.base_url}/api/chat", json=body, timeout=timeout) as r:
                with self._lock:
                    self._active = r
                if self._cancel.is_set():
                    raise Cancelled()
                if r.status_code != 200:
                    r.read()
                    raise OllamaError(self._describe_status(r, model), retryable=r.status_code >= 500)
                for line in r.iter_lines():
                    if self._cancel.is_set():
                        raise Cancelled()
                    if not line:
                        continue
                    ev = json.loads(line)
                    if "error" in ev:
                        raise OllamaError(f"Ollama error: {ev['error']}")
                    msg = ev.get("message") or {}
                    if msg.get("thinking"):
                        yield StreamEvent("thinking", text=msg["thinking"])
                    if msg.get("content"):
                        yield StreamEvent("content", text=msg["content"])
                    if msg.get("tool_calls"):
                        yield StreamEvent("tool_calls", tool_calls=msg["tool_calls"])
                    if ev.get("done"):
                        stats = {k: v for k, v in ev.items() if k.endswith(("_duration", "_count"))}
                        stats["done_reason"] = ev.get("done_reason")
                        yield StreamEvent("done", stats=stats)
        except Cancelled:
            raise
        except (httpx.HTTPError, httpx.StreamError) as exc:
            if self._cancel.is_set():
                raise Cancelled() from exc
            raise OllamaError(self._describe_http_error(exc)) from exc
        finally:
            with self._lock:
                self._active = None

    def cancel(self) -> None:
        """Abort the in-flight request (closing the connection makes Ollama stop generating)."""
        self._cancel.set()
        with self._lock:
            active = self._active
        if active is not None:
            try:
                active.close()
            except Exception:  # closing from another thread can race; the flag still wins
                log.debug("close during cancel raised", exc_info=True)

    def unload(self, model: str) -> None:
        try:
            httpx.post(f"{self.base_url}/api/generate", json={"model": model, "keep_alive": 0}, timeout=10)
        except httpx.HTTPError:
            log.warning("Failed to unload %s", model, exc_info=True)

    # ---- errors ---------------------------------------------------------------
    def _describe_http_error(self, exc: Exception) -> str:
        if isinstance(exc, httpx.ConnectError):
            return f"Can't reach Ollama at {self.base_url}. Is Ollama running?"
        if isinstance(exc, httpx.TimeoutException):
            return "Ollama timed out."
        return f"Ollama request failed: {exc}"

    @staticmethod
    def _describe_status(r: httpx.Response, model: str) -> str:
        try:
            detail = r.json().get("error", "")
        except ValueError:
            detail = r.text[:200]
        if r.status_code == 404 and "not found" in detail:
            return f"Model '{model}' isn't installed. Run: ollama pull {model}"
        return f"Ollama returned {r.status_code}: {detail}"
