"""Service entry point: wires config, scheduler, Ollama client, orchestrator, HTTP API and the panel.

The Qt event loop owns the main thread; HTTP, scheduler and each request run in worker threads.
"""

import logging
import signal
import sys
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from . import __version__, config as config_mod, logging_setup, paths, timeparse
from .llm import OllamaClient, OllamaError
from .notify import Notifier
from .orchestrator import Orchestrator
from .panel.window import Panel
from .scheduler import Item, Scheduler
from .server import AssistantServer
from .tools import load_registry
from .win import instance

log = logging.getLogger("flow_assistant")


class Bridge(QObject):
    """Thread-safe hop from worker threads to the GUI thread (queued signals)."""
    event = Signal(str, object)
    call = Signal(object)  # run a callable on the GUI thread

    def __init__(self):
        super().__init__()
        self.call.connect(self._run)

    @staticmethod
    def _run(fn) -> None:
        fn()


def _fire_message(item: Item, lateness) -> tuple[str, str]:
    late = ""
    if lateness.total_seconds() > 120:
        late = f" (was due {timeparse.format_short_clock(item.fire_at)})"
    if item.kind == "timer":
        started = timeparse.format_short_clock(item.created_at)
        title = f"Timer done{': ' + item.label if item.label else ''}"
        return title, f"Started at {started}{late}"
    if item.kind == "alarm":
        return f"Alarm{': ' + item.label if item.label else ''}", f"{timeparse.format_short_clock(item.fire_at)}{late}"
    return "Reminder", f"{item.label}{late}"


def _check_ollama(llm: OllamaClient, model: str, notifier: Notifier) -> None:
    try:
        available = llm.available_models()
    except OllamaError as exc:
        log.warning("startup check: %s", exc)
        notifier.error("Flow Assistant: Ollama not reachable", str(exc))
        return
    if model not in available and f"{model}:latest" not in available:
        log.warning("startup check: model %s not installed (have %s)", model, available)
        notifier.error("Flow Assistant: model not installed", f"Run: ollama pull {model}")


def _warm_up() -> None:
    """Pay slow one-time costs before the first request: dateparser import, Start menu app index."""
    try:
        timeparse.parse_when("dec 25 10am")
        from .win import apps

        apps.index().apps()
    except Exception:
        log.exception("warm-up failed")


def run(console: bool = False) -> int:
    cfg = config_mod.load()
    logging_setup.setup(str(cfg.get("logging", "level", "INFO")), console=console)
    log.info("Flow Assistant %s starting (config: %s)", __version__, cfg.source or "defaults")

    if not instance.acquire():
        log.info("Another instance is already running; exiting")
        return 0

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Flow Assistant")

    bridge = Bridge()
    notifier = Notifier(dispatch=bridge.call.emit)
    panel = Panel(cfg)
    bridge.event.connect(panel.handle_event)

    def on_fire(item: Item, lateness) -> None:
        title, body = _fire_message(item, lateness)
        if item.kind == "reminder":
            notifier.reminder(title, body)
        else:
            notifier.alarm(title, body)

    def on_missed(items: list[Item]) -> None:
        lines = [f"{i.kind} at {timeparse.format_short_clock(i.fire_at)}"
                 f"{': ' + i.label if i.label else ''}" for i in items[:5]]
        more = f"\n…and {len(items) - 5} more" if len(items) > 5 else ""
        notifier.reminder(f"Missed while the assistant was off ({len(items)})", "\n".join(lines) + more)

    scheduler = Scheduler(paths.db_path(), on_fire=on_fire, on_missed=on_missed)
    llm = OllamaClient(cfg.ollama_url, timeout=cfg.request_timeout)
    registry = load_registry()
    orch = Orchestrator(cfg, registry, llm, scheduler, notifier, emit=bridge.event.emit)

    panel.confirm_requested.connect(orch.confirm)
    panel.cancel_requested.connect(orch.cancel)
    panel.reply_requested.connect(orch.reply)
    panel.pick_requested.connect(orch.pick)

    server = AssistantServer(cfg.port, orch, cfg.model)
    try:
        server.start()
    except OSError as exc:
        log.error("Can't listen on 127.0.0.1:%d: %s", cfg.port, exc)
        notifier.error("Flow Assistant couldn't start", f"Port {cfg.port} is in use. Change [server] port in config.")
        return 1
    scheduler.start()
    threading.Thread(target=_check_ollama, args=(llm, cfg.model, notifier), daemon=True).start()
    threading.Thread(target=_warm_up, name="warm-up", daemon=True).start()

    if console:
        # Let Ctrl+C stop the Qt loop: Python only handles signals when the interpreter runs.
        signal.signal(signal.SIGINT, lambda *_: app.quit())
        keepalive = QTimer(interval=250, timeout=lambda: None)
        keepalive.start()

    log.info("Ready")
    try:
        return app.exec()
    finally:
        log.info("Shutting down")
        scheduler.stop()
        server.stop()
