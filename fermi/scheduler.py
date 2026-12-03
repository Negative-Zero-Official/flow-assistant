"""Alarms, timers and reminders, persisted in SQLite and fired by one background thread.

Wall-clock based: the thread never sleeps longer than 30 s, so items still fire promptly after the PC
wakes from sleep. On startup, items that came due while the service was down are reported as missed.
"""

import logging
import contextlib
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from . import timeparse

log = logging.getLogger(__name__)

MAX_SLEEP = 30.0
LATE_GRACE = timedelta(minutes=2)  # fired later than this → toast says it was late


@dataclass(frozen=True)
class Item:
    id: int
    kind: str  # "alarm" | "timer" | "reminder"
    fire_at: datetime
    label: str
    created_at: datetime
    status: str  # "pending" | "fired" | "cancelled" | "missed"


FireCallback = Callable[[Item, timedelta], None]  # (item, lateness)


class Scheduler:
    def __init__(self, db_path: Path, on_fire: FireCallback, on_missed: Callable[[list[Item]], None]):
        self._db_path = db_path
        self._on_fire = on_fire
        self._on_missed = on_missed
        self._cond = threading.Condition()
        self._stop = False
        self._thread: threading.Thread | None = None
        with self._connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS scheduled (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    fire_at TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    fired_at TEXT
                )"""
            )

    @contextlib.contextmanager
    def _connect(self):
        """Connection that commits on success and is always closed (Windows keeps the file locked otherwise)."""
        db = sqlite3.connect(self._db_path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _row(r: sqlite3.Row) -> Item:
        return Item(
            id=r["id"], kind=r["kind"], fire_at=datetime.fromisoformat(r["fire_at"]), label=r["label"],
            created_at=datetime.fromisoformat(r["created_at"]), status=r["status"],
        )

    # ---- public API ------------------------------------------------------------
    def add(self, kind: str, fire_at: datetime, label: str = "") -> Item:
        if fire_at.tzinfo is None:
            raise ValueError("fire_at must be timezone-aware")
        created = timeparse.now()
        with self._connect() as db:
            cur = db.execute(
                "INSERT INTO scheduled (kind, fire_at, label, created_at) VALUES (?, ?, ?, ?)",
                (kind, fire_at.isoformat(), label, created.isoformat()),
            )
            item_id = cur.lastrowid
        log.info("scheduled %s #%s at %s label=%r", kind, item_id, fire_at.isoformat(), label)
        with self._cond:
            self._cond.notify()
        return Item(item_id, kind, fire_at, label, created, "pending")

    def pending(self) -> list[Item]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM scheduled WHERE status='pending' ORDER BY fire_at").fetchall()
        return [self._row(r) for r in rows]

    def cancel(self, item_id: int) -> bool:
        with self._connect() as db:
            cur = db.execute(
                "UPDATE scheduled SET status='cancelled' WHERE id=? AND status='pending'", (item_id,)
            )
        with self._cond:
            self._cond.notify()
        return cur.rowcount > 0

    def start(self) -> None:
        self._report_missed()
        self._thread = threading.Thread(target=self._run, name="scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify()

    # ---- internals -------------------------------------------------------------
    def _report_missed(self) -> None:
        now = timeparse.now()
        missed = [i for i in self.pending() if now - i.fire_at > LATE_GRACE]
        if not missed:
            return
        with self._connect() as db:
            db.executemany("UPDATE scheduled SET status='missed' WHERE id=?", [(i.id,) for i in missed])
        log.warning("missed while service was down: %s", [i.id for i in missed])
        self._on_missed(missed)

    def _mark_fired(self, item: Item) -> bool:
        with self._connect() as db:
            cur = db.execute(
                "UPDATE scheduled SET status='fired', fired_at=? WHERE id=? AND status='pending'",
                (timeparse.now().isoformat(), item.id),
            )
        return cur.rowcount > 0

    def _run(self) -> None:
        while True:
            with self._cond:
                if self._stop:
                    return
            items = self.pending()
            now = timeparse.now()
            due = [i for i in items if i.fire_at <= now]
            for item in due:
                if self._mark_fired(item):
                    lateness = now - item.fire_at
                    log.info("firing %s #%s (late by %ss)", item.kind, item.id, int(lateness.total_seconds()))
                    try:
                        self._on_fire(item, lateness)
                    except Exception:
                        log.exception("on_fire failed for #%s", item.id)
            upcoming = [i for i in items if i.fire_at > now]
            wait = MAX_SLEEP
            if upcoming:
                wait = min(wait, max(0.05, (upcoming[0].fire_at - timeparse.now()).total_seconds()))
            with self._cond:
                if self._stop:
                    return
                self._cond.wait(wait)
