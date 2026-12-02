"""Load the TOML config: packaged defaults, overlaid with the user's config.toml."""

import logging
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import paths

log = logging.getLogger(__name__)

THINK_MODES = ("off", "on", "auto")


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


@dataclass(frozen=True)
class Config:
    raw: dict[str, Any]
    source: Path | None

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return self.raw.get(section, {}).get(key, default)

    # Frequently used values, validated once here.
    @property
    def model(self) -> str:
        return str(self.get("model", "name"))

    @property
    def ollama_url(self) -> str:
        return str(self.get("model", "ollama_url")).rstrip("/")

    @property
    def keep_alive(self) -> int:
        return max(0, int(self.get("model", "keep_alive_seconds", 60)))

    @property
    def think(self) -> str:
        mode = str(self.get("model", "think", "auto")).lower()
        return mode if mode in THINK_MODES else "auto"

    @property
    def num_ctx(self) -> int:
        return max(2048, int(self.get("model", "num_ctx", 8192)))

    @property
    def request_timeout(self) -> float:
        return float(self.get("model", "request_timeout_seconds", 180))

    @property
    def port(self) -> int:
        return int(self.get("server", "port", 47821))

    @property
    def auto_confirm(self) -> set[str]:
        return set(self.get("confirm", "auto_confirm", []) or [])

    def expand_path(self, section: str, key: str) -> Path:
        return Path(str(self.get(section, key))).expanduser()


def load(path: Path | None = None, *, create: bool = True) -> Config:
    defaults = tomllib.loads(paths.DEFAULT_CONFIG.read_text(encoding="utf-8"))
    path = path or paths.config_path()
    if not path.exists():
        if not create:
            return Config(defaults, None)
        shutil.copyfile(paths.DEFAULT_CONFIG, path)
        log.info("Created default config at %s", path)
    try:
        user = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        log.error("Invalid config %s (%s); using defaults", path, exc)
        return Config(defaults, None)
    return Config(_deep_merge(defaults, user), path)
