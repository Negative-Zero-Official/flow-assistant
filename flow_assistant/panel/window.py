"""The assistant panel: compact, frameless, always-on-top, dark. GUI thread only.

Receives orchestrator events via handle_event() (delivered through a queued Qt signal) and sends
the user's decisions back through the confirm/cancel/reply signals.
"""

import html
import logging

from PySide6.QtCore import QElapsedTimer, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..config import Config
from ..win import focus

log = logging.getLogger(__name__)

COLORS = {
    "bg": "#1b1d23", "border": "#343842", "text": "#e3e5ea", "dim": "#8a909c", "faint": "#5d6370",
    "busy": "#7aa2f7", "wait": "#e0af68", "done": "#9ece6a", "error": "#f7768e",
}

STYLE = f"""
#card {{ background: {COLORS['bg']}; border: 1px solid {COLORS['border']}; border-radius: 12px; }}
QLabel {{ color: {COLORS['text']}; font-size: 13px; }}
#status {{ font-size: 13px; font-weight: 600; }}
#elapsed, #timings, #hint {{ color: {COLORS['faint']}; font-size: 11px; }}
#query {{ color: {COLORS['dim']}; font-style: italic; }}
#body {{ font-size: 14px; }}
#note {{ color: {COLORS['wait']}; font-size: 11px; }}
QPlainTextEdit {{ background: #15171c; color: {COLORS['dim']}; border: 1px solid #262931; border-radius: 6px;
                  font-family: Consolas, 'Cascadia Mono', monospace; font-size: 11px; }}
QToolButton {{ color: {COLORS['dim']}; background: transparent; border: none; font-size: 11px; padding: 0; }}
QToolButton:hover {{ color: {COLORS['text']}; }}
QLineEdit {{ background: #15171c; color: {COLORS['text']}; border: 1px solid {COLORS['busy']}; border-radius: 6px;
             padding: 6px; font-size: 13px; }}
QPushButton {{ background: #262931; color: {COLORS['text']}; border: 1px solid {COLORS['border']};
               border-radius: 6px; padding: 4px 12px; font-size: 12px; }}
QPushButton:hover {{ background: #2f333d; }}
QPushButton#primary {{ background: #2b4170; border-color: {COLORS['busy']}; }}
"""


class Panel(QWidget):
    confirm_requested = Signal(int)
    cancel_requested = Signal(int)
    reply_requested = Signal(int, str)
    pick_requested = Signal(int, int)

    def __init__(self, config: Config):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.config = config
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Flow Assistant")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet(STYLE)
        self.setFixedWidth(int(config.get("panel", "width", 580)))

        self.req_id: int | None = None
        self.mode = "idle"  # idle | busy | confirm | clarify | answer | result | error
        self.copy_text = ""
        self._streamed_content = ""
        self._thinking_expanded = True
        self._details_expanded = False
        self._had_thinking = False

        self._build()
        self._shortcuts()
        self._clock = QElapsedTimer()
        self._tick = QTimer(self, interval=100, timeout=self._update_elapsed)

    # ---- construction ------------------------------------------------------------
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame(self, objectName="card")
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        self.dot = QLabel("●")
        self.status = QLabel("", objectName="status")
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.elapsed = QLabel("", objectName="elapsed")
        head.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.status, 1)
        head.addWidget(self.elapsed, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)

        self.query = QLabel("", objectName="query")
        self.query.setWordWrap(True)
        lay.addWidget(self.query)

        self.think_toggle = QToolButton(clicked=self._toggle_thinking)
        lay.addWidget(self.think_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.think_view = QPlainTextEdit(readOnly=True)
        self.think_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.think_view.setMaximumHeight(150)
        self.think_view.setMinimumHeight(60)
        lay.addWidget(self.think_view)

        self.body = QLabel("", objectName="body")
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.TextFormat.RichText)
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.body)

        self.note = QLabel("", objectName="note")
        lay.addWidget(self.note)

        self.reply = QLineEdit(placeholderText="Type your answer and press Enter…")
        lay.addWidget(self.reply)

        self.details_toggle = QToolButton(clicked=self._toggle_details)
        lay.addWidget(self.details_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.details_view = QPlainTextEdit(readOnly=True)
        self.details_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.details_view.setMaximumHeight(160)
        lay.addWidget(self.details_view)

        foot = QHBoxLayout()
        left = QVBoxLayout()
        left.setSpacing(0)
        self.hint = QLabel("", objectName="hint")
        self.timings = QLabel("", objectName="timings")
        left.addWidget(self.hint)
        left.addWidget(self.timings)
        foot.addLayout(left, 1)
        self.copy_btn = QPushButton("Copy", clicked=self._copy)
        self.cancel_btn = QPushButton("Cancel", clicked=self._cancel)
        self.confirm_btn = QPushButton("Confirm ↵", objectName="primary", clicked=self._confirm)
        for b in (self.copy_btn, self.cancel_btn, self.confirm_btn):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            foot.addWidget(b)
        lay.addLayout(foot)

    def _shortcuts(self) -> None:
        ctx = Qt.ShortcutContext.WindowShortcut
        for key in ("Return", "Enter"):
            QShortcut(QKeySequence(key), self, self._on_enter, context=ctx)
        QShortcut(QKeySequence("Escape"), self, self._cancel, context=ctx)
        QShortcut(QKeySequence(self.config.get("keys", "toggle_thinking", "Ctrl+T")), self,
                  self._toggle_thinking, context=ctx)
        QShortcut(QKeySequence(self.config.get("keys", "toggle_details", "Ctrl+D")), self,
                  self._toggle_details, context=ctx)
        self.copy_shortcut = QShortcut(QKeySequence.StandardKey.Copy, self, self._copy, context=ctx)
        self.pick_shortcuts = []
        for n in range(1, 10):
            sc = QShortcut(QKeySequence(str(n)), self, lambda n=n: self._pick(n - 1), context=ctx)
            sc.setEnabled(False)
            self.pick_shortcuts.append(sc)

    # ---- event handling (from orchestrator) ------------------------------------------
    def handle_event(self, event: str, payload: dict) -> None:
        rid = payload.get("request_id")
        if event == "start":
            self._reset(rid, payload.get("query", ""))
            self._present()
            return
        if rid != self.req_id:
            return  # stale event from a superseded request
        match event:
            case "status":
                self._set_status(payload["text"], payload.get("kind", "busy"))
            case "thinking":
                self._append_thinking(payload["text"])
            case "content":
                self._streamed_content += payload["text"]
                self.body.setText(self._fmt_plain(self._streamed_content))
            case "timings":
                parts = []
                if payload.get("cold"):
                    parts.append(f"load {payload['load']:.1f}s")
                if payload.get("think"):
                    parts.append(f"think {payload['think']:.1f}s")
                parts.append(f"model {payload['total']:.1f}s")
                self.timings.setText(" · ".join(parts))
            case "plan":
                self._show_plan(payload)
            case "clarify":
                self._show_clarify(payload["text"])
            case "answer":
                self._show_answer(payload.get("text", ""), payload.get("note", ""), payload.get("extra", ""))
            case "countdown":
                self.mode = "countdown"
                self._sync_visibility()
            case "result":
                self._show_result(payload["lines"])
            case "restart":
                self._restart(payload.get("query", ""))
            case "close":
                self._close()
        self._fit()

    # ---- states ----------------------------------------------------------------------
    def _reset(self, rid: int, query: str) -> None:
        self.req_id = rid
        self.mode = "busy"
        self.copy_text = ""
        self._streamed_content = ""
        self._had_thinking = False
        self._thinking_expanded = True
        self._details_expanded = False
        self.query.setText(f"“{html.escape(query)}”")
        self.think_view.clear()
        self.body.clear()
        self.note.clear()
        self.timings.clear()
        self.details_view.clear()
        self.reply.clear()
        self._set_status("Starting…", "busy")
        self._clock.start()
        self._tick.start()
        self._sync_visibility()

    def _restart(self, query: str) -> None:
        self.mode = "busy"
        self._streamed_content = ""
        self.query.setText(f"↳ “{html.escape(query)}”")
        self.think_view.clear()
        self.body.clear()
        self.note.clear()
        self.reply.clear()
        self._had_thinking = False
        self._clock.start()
        self._tick.start()
        self._sync_visibility()

    def _set_status(self, text: str, kind: str) -> None:
        self.status.setText(text)
        color = COLORS.get(kind, COLORS["busy"])
        self.dot.setStyleSheet(f"color: {color}; font-size: 13px;")
        self.status.setStyleSheet(f"color: {color if kind == 'error' else COLORS['text']};")
        if kind in ("wait", "done", "error"):
            self._tick.stop()
            self._update_elapsed()
        if kind == "error" and self.mode == "busy":
            self.mode = "error"
            self._sync_visibility()

    def _append_thinking(self, text: str) -> None:
        if not self._had_thinking:
            self._had_thinking = True
            self._sync_visibility()
        cursor = self.think_view.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text)
        self.think_view.setTextCursor(cursor)
        self.think_view.ensureCursorVisible()

    def _show_plan(self, payload: dict) -> None:
        items = payload["items"]
        rows = []
        self._choice_count = 0
        for i, item in enumerate(items, 1):
            prefix = f"{i}. " if len(items) > 1 else ""
            rows.append(f"<div style='margin-bottom:4px'>{prefix}{html.escape(item['description'])}</div>")
            if item.get("error"):
                rows.append(f"<div style='color:{COLORS['error']}; font-size:12px; margin-left:12px'>"
                            f"{html.escape(item['error'])}</div>")
            if item.get("choices") and not self._choice_count:
                self._choice_count = len(item["choices"])
                for n, label in enumerate(item["choices"], 1):
                    rows.append(f"<div style='margin-left:12px; color:{COLORS['text']}'>"
                                f"<span style='color:{COLORS['busy']}; font-weight:600'>{n}</span>&nbsp; "
                                f"{html.escape(label)}</div>")
        self.body.setText("".join(rows))
        self.note.setText(f"from {payload.get('source', '')}")
        self.details_view.setPlainText(payload.get("raw_json", ""))
        if payload.get("blocked"):
            self.mode = "error"
        elif payload.get("choosing"):
            self.mode = "choose"
        elif payload.get("needs_confirm"):
            self.mode = "confirm"
        else:
            self.mode = "busy"  # read-only tools run immediately; result follows
        self._collapse_thinking_if_configured()
        self._sync_visibility()

    def _show_clarify(self, text: str) -> None:
        self.mode = "clarify"
        self.body.setText(self._fmt_plain(text))
        self.note.setText("The assistant needs more information")
        self._collapse_thinking_if_configured()
        self._sync_visibility()
        self.reply.setFocus()

    def _show_answer(self, text: str, note: str, extra: str = "") -> None:
        self.mode = "answer"
        self.copy_text = text
        body = self._fmt_plain(text) if text else ""
        if extra:
            body += f"<div style='color:{COLORS['dim']}; font-size:12px; margin-top:6px'>{self._fmt_plain(extra)}</div>"
        self.body.setText(body)
        self.note.setText(note)
        self._collapse_thinking_if_configured()
        self._sync_visibility()

    def _show_result(self, lines: list[str]) -> None:
        self.mode = "result"
        self.copy_text = "\n".join(lines)
        self.body.setText("<br>".join(html.escape(line) for line in lines))
        self._collapse_thinking_if_configured()
        self._sync_visibility()

    def _close(self) -> None:
        self._tick.stop()
        self.mode = "idle"
        self.req_id = None
        self.hide()

    # ---- visibility / layout ---------------------------------------------------------
    def _sync_visibility(self) -> None:
        m = self.mode
        show_think = self._had_thinking
        self.think_toggle.setVisible(show_think)
        self.think_toggle.setText(("▾ " if self._thinking_expanded else "▸ ") + "Thinking  (Ctrl+T)")
        self.think_view.setVisible(show_think and self._thinking_expanded)
        self.body.setVisible(bool(self.body.text()))
        self.note.setVisible(bool(self.note.text()))
        self.reply.setVisible(m == "clarify")
        has_details = bool(self.details_view.toPlainText())
        self.details_toggle.setVisible(has_details)
        self.details_toggle.setText(("▾ " if self._details_expanded else "▸ ") + "Details  (Ctrl+D)")
        self.details_view.setVisible(has_details and self._details_expanded)
        self.confirm_btn.setVisible(m == "confirm")
        self.copy_btn.setVisible(m in ("answer", "result") and bool(self.copy_text))
        self.copy_shortcut.setEnabled(m in ("answer", "result"))
        for i, sc in enumerate(self.pick_shortcuts):
            sc.setEnabled(m == "choose" and i < getattr(self, "_choice_count", 0))
        self.cancel_btn.setText("Cancel" if m in ("busy", "confirm", "clarify", "choose", "countdown") else "Close")
        self.hint.setText({
            "busy": "Esc cancel",
            "confirm": "Enter confirm · Esc cancel",
            "choose": "1–9 pick · Esc cancel",
            "countdown": "Enter do it now · Esc cancel",
            "clarify": "Enter send · Esc cancel",
            "answer": "Ctrl+C copy · Esc close",
            "result": "Ctrl+C copy · Esc close",
            "error": "Esc close",
        }.get(m, ""))
        self._fit()

    def _collapse_thinking_if_configured(self) -> None:
        if self.config.get("panel", "collapse_thinking_when_done", True):
            self._thinking_expanded = False

    def _fit(self) -> None:
        QTimer.singleShot(0, self._do_fit)

    def _do_fit(self) -> None:
        self.adjustSize()
        self._place()

    def _place(self) -> None:
        screen = None
        if self.config.get("panel", "monitor", "cursor") == "cursor":
            screen = QGuiApplication.screenAt(QCursor.pos())
        screen = screen or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + int(self.config.get("panel", "top_offset", 72))
        self.move(x, y)

    def _present(self) -> None:
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        self.activateWindow()
        self._grab_focus()
        # Flow Launcher hides itself right after handing off and may give focus back to the
        # previous window; re-assert shortly after.
        QTimer.singleShot(150, self._grab_focus)
        QTimer.singleShot(500, self._grab_focus)

    def _grab_focus(self) -> None:
        if not self.isVisible():
            return
        hwnd = int(self.winId())
        if focus.foreground_hwnd() != hwnd:
            ok = focus.force_foreground(hwnd)
            log.debug("focus grab ok=%s", ok)
        self.activateWindow()
        if self.mode == "clarify":
            self.reply.setFocus()
        else:
            self.setFocus()

    def _update_elapsed(self) -> None:
        if self._clock.isValid():
            self.elapsed.setText(f"{self._clock.elapsed() / 1000:.1f}s")

    @staticmethod
    def _fmt_plain(text: str) -> str:
        return html.escape(text).replace("\n", "<br>")

    # ---- user actions ----------------------------------------------------------------
    def _pick(self, index: int) -> None:
        if self.mode == "choose" and self.req_id is not None:
            self.pick_requested.emit(self.req_id, index)

    def _on_enter(self) -> None:
        if self.mode == "confirm":
            self._confirm()
        elif self.mode == "countdown" and self.req_id is not None:
            self.confirm_requested.emit(self.req_id)
        elif self.mode == "clarify":
            text = self.reply.text().strip()
            if text and self.req_id is not None:
                self.reply_requested.emit(self.req_id, text)

    def _confirm(self) -> None:
        if self.mode == "confirm" and self.req_id is not None:
            self.mode = "busy"
            self._set_status("Running…", "busy")
            self._sync_visibility()
            self.confirm_requested.emit(self.req_id)

    def _cancel(self) -> None:
        if self.req_id is not None:
            self.cancel_requested.emit(self.req_id)
        self._close()

    def _copy(self) -> None:
        if self.copy_text:
            QGuiApplication.clipboard().setText(self.copy_text)
            self.hint.setText("Copied ✓ · Esc close")

    def _toggle_thinking(self) -> None:
        if self._had_thinking:
            self._thinking_expanded = not self._thinking_expanded
            self._sync_visibility()

    def _toggle_details(self) -> None:
        if self.details_view.toPlainText():
            self._details_expanded = not self._details_expanded
            self._sync_visibility()
