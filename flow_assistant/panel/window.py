"""The assistant panel: compact, frameless, always-on-top. GUI thread only.

Receives orchestrator events via handle_event() (delivered through a queued Qt signal) and sends
the user's decisions back through the confirm/cancel/reply/pick signals.

Design: Windows 11 (Fluent) dark. Segoe UI Variable, Segoe Fluent Icons, the user's own accent colour
(the "light 2" shade Windows uses on dark surfaces), a list card of actions with one icon per tool,
and dialog-style buttons where the accent button is the Enter default and Esc cancels.
"""

import ctypes
import logging

from PySide6.QtCore import QElapsedTimer, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFontDatabase,
    QGuiApplication,
    QKeySequence,
    QPainter,
    QShortcut,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..config import Config
from ..win import focus, theme

log = logging.getLogger(__name__)

# Windows 11 dark-theme surfaces and text.
C = {
    "panel": "#2C2C2C",
    "panel_line": "#404040",
    "list": "#262626",
    "list_line": "#333333",
    "tile": "#383838",
    "hover": "#363636",
    "control": "#373737",
    "control_hover": "#3D3D3D",
    "control_line": "#454545",
    "text": "#FFFFFF",
    "secondary": "#C5C5C5",
    "tertiary": "#9D9D9D",
    "success": "#6CCB5F",
    "critical": "#FF99A4",
}

SHADOW = 18  # transparent margin around the card for the drop shadow

# Segoe Fluent Icons (Windows 11) / Segoe MDL2 Assets (Windows 10) code points.
ICONS = {
    "set_timer": "", "set_alarm": "", "set_reminder": "", "cancel_scheduled": "",
    "list_scheduled": "", "copy_to_clipboard": "", "media_control": "", "note_add": "",
    "open_app": "", "open_folder": "", "open_url": "", "web_search": "",
    "power": "", "calculate": "", "system_status": "", "set_volume": "",
    "change_volume": "", "unmute": "", "mute": "", "todo_add": "",
    "todo_list": "", "todo_done": "", "answer": "",
}
ICON_DEFAULT, ICON_ERROR, ICON_DONE = "", "", ""
CHEVRON_RIGHT, CHEVRON_DOWN = "", ""


def _icon_font() -> str:
    families = QFontDatabase.families()
    return "Segoe Fluent Icons" if "Segoe Fluent Icons" in families else "Segoe MDL2 Assets"


def _animations_enabled() -> bool:
    """Windows' "Animation effects" setting (Settings → Accessibility → Visual effects)."""
    try:
        value = ctypes.c_int(1)
        SPI_GETCLIENTAREAANIMATION = 0x1042
        ctypes.windll.user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(value), 0)
        return bool(value.value)
    except (AttributeError, OSError):
        return True


def _on_color(hex_color: str) -> str:
    """Black or white, whichever reads better on the given fill."""
    c = QColor(hex_color)
    lum = 0.2126 * c.redF() ** 2.2 + 0.7152 * c.greenF() ** 2.2 + 0.0722 * c.blueF() ** 2.2
    return "#000000" if lum > 0.18 else "#FFFFFF"


def _rgba(color: QColor, alpha: float) -> str:
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {alpha:.2f})"


def _style(accent: str, icon_font: str) -> str:
    acc = QColor(accent)
    on_accent = _on_color(accent)
    text_font = "'Segoe UI Variable Text', 'Segoe UI'"
    return f"""
#card {{ background: {C['panel']}; border: 1px solid {C['panel_line']}; border-radius: 8px; }}
QLabel {{ color: {C['text']}; font-family: {text_font}; font-size: 14px; }}
#query {{ font-family: 'Segoe UI Variable Display', 'Segoe UI'; font-size: 18px; font-weight: 600; }}
#status {{ color: {C['secondary']}; font-size: 13px; }}
#status[kind="error"] {{ color: {C['critical']}; }}
#status[kind="done"] {{ color: {C['success']}; }}
#elapsed, #meta {{ color: {C['tertiary']}; font-size: 12px; }}
#list {{ background: {C['list']}; border: 1px solid {C['list_line']}; border-radius: 6px; }}
#rowLine {{ background: {C['list_line']}; border: none; }}
#tile {{ background: {C['tile']}; border-radius: 6px; color: {accent}; font-family: '{icon_font}'; font-size: 16px; }}
#tile[tone="error"] {{ color: {C['critical']}; }}
#tile[tone="done"] {{ color: {C['success']}; }}
#rowDetail {{ color: {C['tertiary']}; font-size: 12px; }}
#rowDetail[tone="error"] {{ color: {C['critical']}; }}
#choice {{ border-radius: 6px; }}
#choice:hover {{ background: {C['hover']}; }}
#key {{ border: 1px solid {C['control_line']}; border-radius: 4px; color: {C['secondary']};
        font-size: 12px; font-weight: 600; }}
#choiceDetail {{ color: {C['tertiary']}; font-size: 13px; }}
#answer {{ font-size: 16px; }}
#answerExtra {{ color: {C['tertiary']}; font-size: 13px; }}
#toggle {{ color: {C['secondary']}; font-size: 12px; }}
#toggleIcon {{ color: {C['tertiary']}; font-family: '{icon_font}'; font-size: 9px; }}
#toggleKey {{ color: {C['tertiary']}; font-size: 12px; }}
QPlainTextEdit {{ background: {C['list']}; color: {C['secondary']}; border: 1px solid {C['list_line']};
                  border-radius: 6px; padding: 4px 6px; font-family: {text_font}; font-size: 12px; }}
QPlainTextEdit#code {{ font-family: 'Cascadia Mono', Consolas, monospace; font-size: 11px; }}
QLineEdit {{ background: {C['control']}; color: {C['text']}; border: 1px solid {C['control_line']};
             border-bottom: 2px solid {accent}; border-radius: 4px; padding: 6px 10px;
             font-family: {text_font}; font-size: 14px;
             selection-background-color: {accent}; selection-color: {on_accent}; }}
QPushButton {{ background: {C['control']}; color: {C['text']}; border: 1px solid {C['control_line']};
               border-radius: 4px; padding: 5px 18px; min-width: 64px; font-family: {text_font}; font-size: 13px; }}
QPushButton:hover {{ background: {C['control_hover']}; }}
QPushButton:pressed {{ background: {C['control']}; color: {C['secondary']}; }}
QPushButton#primary {{ background: {accent}; color: {on_accent}; border: 1px solid {accent}; }}
QPushButton#primary:hover {{ background: {_rgba(acc, 0.9)}; }}
QPushButton#primary:pressed {{ background: {_rgba(acc, 0.8)}; }}
QScrollBar:vertical {{ background: transparent; width: 6px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #5A5A5A; border-radius: 3px; min-height: 20px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
"""


def _restyle(widget: QWidget, **props) -> None:
    for name, value in props.items():
        widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _label(text: str, name: str, wrap: bool = False) -> QLabel:
    label = QLabel(text, objectName=name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    return label


class ProgressLine(QWidget):
    """Fluent indeterminate progress: a short accent bar sliding along a 3 px track."""

    def __init__(self, accent: str, animate: bool):
        super().__init__()
        self.setFixedHeight(11)  # 8 px gap above a 3 px bar
        self._accent = QColor(accent)
        self._animate = animate
        self._running = False
        self._clock = QElapsedTimer()
        self._timer = QTimer(self, interval=16, timeout=self.update)

    def set_running(self, running: bool) -> None:
        if running == self._running:
            return
        self._running = running
        self.setVisible(running)
        if running and self._animate:
            self._clock.start()
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def paintEvent(self, _event) -> None:
        if not self._running:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        w, h, top = float(self.width()), 3.0, float(self.height() - 3)
        if not self._animate:  # static: a dim full-width bar
            p.setBrush(QColor(_rgba(self._accent, 0.45)))
            p.drawRoundedRect(QRectF(0, top, w, h), 1.5, 1.5)
            return
        t = (self._clock.elapsed() % 1800) / 1800
        seg = w * 0.32
        x = -seg + (w + seg) * (t * t * (3 - 2 * t))  # ease in-out across the track
        left, right = max(0.0, x), min(w, x + seg)
        if right > left:
            p.setBrush(self._accent)
            p.drawRoundedRect(QRectF(left, top, right - left, h), 1.5, 1.5)


class ChoiceRow(QFrame):
    """One pickable option: [n]  Title ............ detail."""

    picked = Signal(int)

    def __init__(self, index: int, title: str, detail: str):
        super().__init__(objectName="choice")
        self.index = index
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(16)
        key = _label(str(index + 1), "key")
        key.setFixedSize(24, 24)
        key.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(key)
        lay.addWidget(_label(title, "rowTitle"), 1)
        if detail:
            lay.addWidget(_label(detail, "choiceDetail"))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.picked.emit(self.index)


class Toggle(QWidget):
    """A quiet show/hide control: chevron, title, shortcut."""

    clicked = Signal()

    def __init__(self, title: str, shortcut: str):
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.icon = _label(CHEVRON_RIGHT, "toggleIcon")
        lay.addWidget(self.icon)
        lay.addWidget(_label(title, "toggle"))
        lay.addSpacing(2)
        lay.addWidget(_label(shortcut, "toggleKey"))

    def set_open(self, is_open: bool) -> None:
        self.icon.setText(CHEVRON_DOWN if is_open else CHEVRON_RIGHT)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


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
        self.accent = str(config.get("panel", "accent", "") or "").strip() or theme.accent_color()
        if not QColor.isValidColorName(self.accent):
            log.warning("panel.accent %r is not a colour; using the default", self.accent)
            self.accent = theme.DEFAULT_ACCENT
        self.icon_font = _icon_font()
        self.setStyleSheet(_style(self.accent, self.icon_font))
        self.setFixedWidth(int(config.get("panel", "width", 580)) + 2 * SHADOW)

        self.req_id: int | None = None
        self.mode = "idle"  # idle | busy | confirm | choose | countdown | clarify | answer | result | error
        self.copy_text = ""
        self._streamed_content = ""
        self._thinking_expanded = True
        self._details_expanded = False
        self._had_thinking = False
        self._plan_count = 0
        self._choice_count = 0
        self._who = ""
        self._timing = ""

        self._animate = _animations_enabled()
        self._build()
        self._shortcuts()
        self._clock = QElapsedTimer()
        self._tick = QTimer(self, interval=100, timeout=self._update_elapsed)

    # ---- construction ------------------------------------------------------------
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW, SHADOW // 2, SHADOW, SHADOW + 6)
        # _do_fit() sizes the window exactly; the default constraint would impose a minimum height
        # estimated at a narrower width, leaving empty space under wrapped text.
        outer.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        card = QFrame(self, objectName="card")
        shadow = QGraphicsDropShadowEffect(card, blurRadius=40)
        shadow.setOffset(0, 10)
        shadow.setColor(QColor(0, 0, 0, 130))
        card.setGraphicsEffect(shadow)
        outer.addWidget(card)

        # Hidden widgets take no space or spacing in a box layout, so one spacing value serves every state.
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(12)

        header = QVBoxLayout()
        header.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(12)
        self.query = _label("", "query", wrap=True)
        self.query.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.elapsed = _label("", "elapsed")
        top.addWidget(self.query, 1)
        top.addWidget(self.elapsed, 0, Qt.AlignmentFlag.AlignTop)
        header.addLayout(top)
        self.status = _label("", "status", wrap=True)
        header.addWidget(self.status)
        self.progress = ProgressLine(self.accent, self._animate)
        header.addWidget(self.progress)
        lay.addLayout(header)

        self.prose = _label("", "prose", wrap=True)  # clarifying question / streamed model text
        self.prose.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.prose)

        self.list = QFrame(objectName="list")
        self.list_lay = QVBoxLayout(self.list)
        self.list_lay.setContentsMargins(0, 0, 0, 0)
        self.list_lay.setSpacing(0)
        lay.addWidget(self.list)

        self.reply = QLineEdit(placeholderText="Tomorrow at 9, to call the dentist")
        lay.addWidget(self.reply)

        self.toggles = QWidget()
        toggles = QHBoxLayout(self.toggles)
        toggles.setContentsMargins(0, 0, 0, 0)
        toggles.setSpacing(20)
        self.think_toggle = Toggle("Reasoning", self.config.get("keys", "toggle_thinking", "Ctrl+T"))
        self.think_toggle.clicked.connect(self._toggle_thinking)
        self.details_toggle = Toggle("Tool calls", self.config.get("keys", "toggle_details", "Ctrl+D"))
        self.details_toggle.clicked.connect(self._toggle_details)
        toggles.addWidget(self.think_toggle)
        toggles.addWidget(self.details_toggle)
        toggles.addStretch(1)
        self.toggles.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        lay.addWidget(self.toggles)

        self.think_view = QPlainTextEdit(readOnly=True)
        self.think_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.think_view.setFixedHeight(40)
        lay.addWidget(self.think_view)

        self.details_view = QPlainTextEdit(readOnly=True, objectName="code")
        self.details_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.details_view.setMaximumHeight(160)
        lay.addWidget(self.details_view)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.meta = _label("", "meta", wrap=True)
        self.meta.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        foot.addWidget(self.meta, 1)
        self.copy_btn = QPushButton("Copy", clicked=self._copy, toolTip="Ctrl+C")
        self.cancel_btn = QPushButton("Cancel", clicked=self._cancel, toolTip="Esc")
        self.confirm_btn = QPushButton("Run", objectName="primary", clicked=self._on_enter, toolTip="Enter")
        for b in (self.copy_btn, self.cancel_btn, self.confirm_btn):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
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

    # ---- list rows -------------------------------------------------------------------
    def _clear_list(self) -> None:
        while (item := self.list_lay.takeAt(0)) is not None:
            if (w := item.widget()) is not None:
                w.hide()
                w.deleteLater()

    def _add_row(self, widget: QWidget, divider: bool = True) -> None:
        if divider and self.list_lay.count():
            line = QFrame(objectName="rowLine")
            line.setFixedHeight(1)
            self.list_lay.addWidget(line)
        self.list_lay.addWidget(widget)

    def _item_row(self, glyph: str, title: str, detail: str = "", tone: str = "") -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(12)
        tile = _label(glyph, "tile")
        tile.setFixedSize(32, 32)
        tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if tone:
            tile.setProperty("tone", tone)
        lay.addWidget(tile, 0, Qt.AlignmentFlag.AlignTop if detail else Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(_label(title, "rowTitle", wrap=True))
        if detail:
            d = _label(detail, "rowDetail", wrap=True)
            if tone == "error":
                d.setProperty("tone", "error")
            text.addWidget(d)
        lay.addLayout(text, 1)
        return row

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
                self.prose.setText(self._streamed_content)
                self._sync_visibility()
            case "timings":
                self._timing = self._fmt_timings(payload)
                self._update_meta()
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
        self._plan_count = self._choice_count = 0
        self._who = self._timing = ""
        self.query.setText(query)
        self.think_view.clear()
        self.prose.clear()
        self._clear_list()
        self.details_view.clear()
        self.reply.clear()
        self._set_status("Starting…", "busy")
        self._clock.start()
        self._tick.start()
        self._sync_visibility()

    def _restart(self, query: str) -> None:
        self.mode = "busy"
        self._streamed_content = ""
        self.query.setText(query)
        self.think_view.clear()
        self.prose.clear()
        self._clear_list()
        self.reply.clear()
        self._had_thinking = False
        self._who = self._timing = ""
        self._clock.start()
        self._tick.start()
        self._sync_visibility()

    def _set_status(self, text: str, kind: str) -> None:
        self.status.setText(text)
        _restyle(self.status, kind=kind)
        self.progress.set_running(kind == "busy")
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
        self._size_thinking()
        self.think_view.ensureCursorVisible()

    def _size_thinking(self) -> None:
        """Grow the reasoning view with its text, up to seven lines, then scroll."""
        view = self.think_view
        line = view.fontMetrics().lineSpacing()
        lines = view.document().size().height()  # QPlainTextEdit reports wrapped lines
        chrome = int(2 * view.document().documentMargin()) + 12
        view.setFixedHeight(int(min(max(lines, 1), 7) * line) + chrome)

    def _show_plan(self, payload: dict) -> None:
        items = payload["items"]
        self._plan_count = len(items)
        self._choice_count = 0
        self._streamed_content = ""
        self.prose.clear()
        self._clear_list()
        for item in items:
            title, detail = self._split_description(item["description"])
            if item.get("error"):
                self._add_row(self._item_row(ICON_ERROR, title, item["error"], tone="error"))
                continue
            self._add_row(self._item_row(ICONS.get(item.get("tool", ""), ICON_DEFAULT), title, detail))
            if item.get("choices") and not self._choice_count:
                self._choice_count = len(item["choices"])
                box = QWidget()
                box_lay = QVBoxLayout(box)
                box_lay.setContentsMargins(6, 0, 6, 6)
                box_lay.setSpacing(2)
                for n, label in enumerate(item["choices"]):
                    row = ChoiceRow(n, *self._split_description(label))
                    row.picked.connect(self._pick)
                    box_lay.addWidget(row)
                self._add_row(box, divider=False)
        source = payload.get("source", "")
        self._who = "Understood without the model" if source.startswith("fast path") else f"Planned by {source}"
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
        self.prose.setText(text)
        self._collapse_thinking_if_configured()
        self._sync_visibility()
        self.reply.setFocus()

    def _show_answer(self, text: str, note: str, extra: str = "") -> None:
        self.mode = "answer"
        self.copy_text = text
        self.prose.clear()
        self._clear_list()
        box = QWidget()
        box_lay = QVBoxLayout(box)
        box_lay.setContentsMargins(14, 12, 14, 12)
        box_lay.setSpacing(6)
        if text:
            a = _label(text, "answer", wrap=True)
            a.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box_lay.addWidget(a)
        if extra:
            box_lay.addWidget(_label(extra, "answerExtra", wrap=True))
        self._add_row(box)
        if note:
            self._who = note
        self._collapse_thinking_if_configured()
        self._sync_visibility()

    def _show_result(self, lines: list[str]) -> None:
        self.mode = "result"
        self.copy_text = "\n".join(lines)
        self.prose.clear()
        self._clear_list()
        for line in lines:
            self._add_row(self._item_row(ICON_DONE, line, tone="done"))
        self._collapse_thinking_if_configured()
        self._sync_visibility()

    def _close(self) -> None:
        self._tick.stop()
        self.progress.set_running(False)
        self.mode = "idle"
        self.req_id = None
        self.hide()

    # ---- visibility / layout ---------------------------------------------------------
    def _sync_visibility(self) -> None:
        m = self.mode
        self.elapsed.setVisible(m == "busy")
        self.prose.setVisible(bool(self.prose.text()))
        self.list.setVisible(self.list_lay.count() > 0)
        self.reply.setVisible(m == "clarify")

        show_think = self._had_thinking
        has_details = bool(self.details_view.toPlainText())
        self.toggles.setVisible(show_think or has_details)
        self.think_toggle.setVisible(show_think)
        self.think_toggle.set_open(self._thinking_expanded)
        self.think_view.setVisible(show_think and self._thinking_expanded)
        self.details_toggle.setVisible(has_details)
        self.details_toggle.set_open(self._details_expanded)
        self.details_view.setVisible(has_details and self._details_expanded)

        self.confirm_btn.setVisible(m in ("confirm", "countdown", "clarify"))
        if m == "confirm":
            self.confirm_btn.setText({1: "Run", 2: "Run both"}.get(self._plan_count, f"Run all {self._plan_count}"))
        elif m == "countdown":
            self.confirm_btn.setText("Do it now")
        elif m == "clarify":
            self.confirm_btn.setText("Send")
        self.copy_btn.setVisible(m in ("answer", "result") and bool(self.copy_text))
        self.copy_btn.setText("Copy")
        self.copy_shortcut.setEnabled(m in ("answer", "result"))
        for i, sc in enumerate(self.pick_shortcuts):
            sc.setEnabled(m == "choose" and i < self._choice_count)
        self.cancel_btn.setText("Cancel" if m in ("busy", "confirm", "clarify", "choose", "countdown") else "Close")
        self._update_meta()
        self._fit()

    def _update_meta(self) -> None:
        self.meta.setText("    ".join(p for p in (self._who, self._timing) if p))

    @staticmethod
    def _fmt_timings(payload: dict) -> str:
        extra = []
        if payload.get("think"):
            extra.append(f"{payload['think']:.1f}s thinking")
        if payload.get("cold"):
            extra.append(f"{payload['load']:.1f}s loading")
        out = f"{payload['total']:.1f}s"
        return f"{out} ({', '.join(extra)})" if extra else out

    @staticmethod
    def _split_description(text: str) -> tuple[str, str]:
        """'Set timer — 10 min, ends 4:15 PM — “pasta”' → ('Set timer', '10 min, ends 4:15 PM, “pasta”')."""
        head, *rest = text.split(" — ")
        return head, ", ".join(rest)

    def _collapse_thinking_if_configured(self) -> None:
        if self.config.get("panel", "collapse_thinking_when_done", True):
            self._thinking_expanded = False

    def _fit(self) -> None:
        QTimer.singleShot(0, self._do_fit)

    def _do_fit(self) -> None:
        # adjustSize() guesses wrapped-label heights at the wrong width and leaves slack that the layout
        # then hands to some row; size from the true height at the fixed width instead.
        self.resize(self.width(), self.layout().totalHeightForWidth(self.width()))
        self._place()

    def _place(self) -> None:
        screen = None
        if self.config.get("panel", "monitor", "cursor") == "cursor":
            screen = QGuiApplication.screenAt(QCursor.pos())
        screen = screen or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + int(self.config.get("panel", "top_offset", 72)) - SHADOW // 2
        self.move(x, y)

    def _present(self) -> None:
        self._do_fit()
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
            self.copy_btn.setText("Copied")

    def _toggle_thinking(self) -> None:
        if self._had_thinking:
            self._thinking_expanded = not self._thinking_expanded
            self._sync_visibility()

    def _toggle_details(self) -> None:
        if self.details_view.toPlainText():
            self._details_expanded = not self._details_expanded
            self._sync_visibility()
