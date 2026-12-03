"""Index of launchable apps from the Start menu (desktop shortcuts and Store apps alike), via Get-StartApps.

Cached to disk and refreshed in the background every 30 minutes; launching goes through
shell:AppsFolder\\<AppID>, which works for both kinds of app.
"""

import json
import logging
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass

from rapidfuzz import fuzz

from .. import paths

log = logging.getLogger(__name__)

REFRESH_SECONDS = 30 * 60
_JUNK = ("uninstall", "help", "documentation", "manual", "website", "web site", "readme", "release notes",
         "faq", "support", "donate", "homepage", "license", "changelog", "what's new", "online documentation")


@dataclass(frozen=True)
class App:
    name: str
    app_id: str


class AppIndex:
    def __init__(self) -> None:
        self._apps: list[App] = []
        self._loaded_at = 0.0
        self._lock = threading.Lock()
        self._cache = paths.data_dir() / "apps.json"

    def apps(self) -> list[App]:
        with self._lock:
            if not self._apps:
                self._load_cache_or_refresh()
            stale = time.time() - self._loaded_at > REFRESH_SECONDS
        if stale:
            threading.Thread(target=self.refresh, name="app-index", daemon=True).start()
        return self._apps

    def _load_cache_or_refresh(self) -> None:
        try:
            data = json.loads(self._cache.read_text(encoding="utf-8"))
            self._apps = [App(a["name"], a["app_id"]) for a in data["apps"]]
            self._loaded_at = data["loaded_at"]
            return
        except (OSError, ValueError, KeyError):
            pass
        self._refresh_locked()

    def refresh(self) -> None:
        with self._lock:
            self._refresh_locked()

    def _refresh_locked(self) -> None:
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
               "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"]
        try:
            out = subprocess.run(cmd, capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            raw = json.loads(out.stdout.decode("utf-8-sig") or "[]")
        except (OSError, subprocess.TimeoutExpired, ValueError):
            log.exception("Get-StartApps failed")
            return
        if isinstance(raw, dict):
            raw = [raw]
        seen, apps = set(), []
        for a in raw:
            name, app_id = (a.get("Name") or "").strip(), a.get("AppID") or ""
            if name and app_id and name.lower() not in seen:
                seen.add(name.lower())
                apps.append(App(name, app_id))
        self._apps = apps
        self._loaded_at = time.time()
        try:
            self._cache.write_text(json.dumps({"loaded_at": self._loaded_at,
                                               "apps": [a.__dict__ for a in apps]}), encoding="utf-8")
        except OSError:
            log.warning("couldn't write app cache", exc_info=True)
        log.info("App index: %d apps", len(apps))

    def match(self, query: str, limit: int = 5) -> list[tuple[float, App]]:
        q = " ".join(query.lower().replace("-", " ").split())
        q = _BUILTIN_ALIASES.get(q, q)
        scored = [(score_name(q, app.name), app) for app in self.apps()]
        scored.sort(key=lambda s: (-s[0], len(s[1].name)))
        return scored[:limit]


_BUILTIN_ALIASES = {"vscode": "visual studio code", "vs code": "visual studio code", "cmd": "command prompt",
                    "explorer": "file explorer", "control panel": "control panel", "ps": "photoshop"}
_WORD = re.compile(r"[a-z0-9+#]+")


def score_name(q: str, name: str) -> float:
    """0-100 similarity of a spoken app name to a Start menu entry, word-aware.

    Whole-word matches beat prefixes beat fuzzy matches; 'vs' matches the initials of 'Visual Studio';
    unmatched extra words in the app name cost a little; help/uninstall entries are pushed down.
    """
    lname = name.lower()
    if lname == q:
        return 100.0
    q_words, n_words = _WORD.findall(q), _WORD.findall(lname)
    if not q_words or not n_words:
        return 0.0
    covered: set[int] = set()
    total = 0.0
    for w in q_words:
        best, best_cover = 0.0, set()
        for i, nw in enumerate(n_words):
            if w == nw:
                s = 100.0
            elif nw.startswith(w) and len(w) >= 3:
                s = 90.0
            else:
                r = fuzz.ratio(w, nw)
                s = r * 0.9 if r >= 80 else 0.0
            if s > best:
                best, best_cover = s, {i}
        if 2 <= len(w) <= 4:  # acronym over consecutive words: "vs" -> visual studio
            for i in range(len(n_words) - len(w) + 1):
                if "".join(x[0] for x in n_words[i:i + len(w)]) == w and 95.0 > best:
                    best, best_cover = 95.0, set(range(i, i + len(w)))
        total += best
        covered |= best_cover
    token_score = total / len(q_words) - 3 * len(set(range(len(n_words))) - covered)
    score = max(token_score, 0.8 * fuzz.WRatio(q, lname))
    if any(j in lname for j in _JUNK) and not any(j in q for j in _JUNK):
        score -= 25
    return score


def launch(app: App) -> None:
    os.startfile(f"shell:AppsFolder\\{app.app_id}")


_index: AppIndex | None = None


def index() -> AppIndex:
    global _index
    if _index is None:
        _index = AppIndex()
    return _index
