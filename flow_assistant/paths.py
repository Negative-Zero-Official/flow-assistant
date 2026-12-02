"""Per-user locations. Everything the service writes lives under %LOCALAPPDATA%\\FlowAssistant."""

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = PACKAGE_DIR / "assets"
ICON_PATH = ASSETS_DIR / "icon.png"
DEFAULT_CONFIG = PACKAGE_DIR / "default_config.toml"


def data_dir() -> Path:
    override = os.environ.get("FLOW_ASSISTANT_HOME")
    base = Path(override) if override else Path(os.environ["LOCALAPPDATA"]) / "FlowAssistant"
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_path() -> Path:
    return data_dir() / "config.toml"


def db_path() -> Path:
    return data_dir() / "assistant.db"


def log_dir() -> Path:
    d = data_dir() / "logs"
    d.mkdir(exist_ok=True)
    return d


def service_file() -> Path:
    """Written on startup: port, auth token, pid. Read by the Flow Launcher plugin."""
    return data_dir() / "service.json"


def install_file() -> Path:
    """Written by setup.ps1: the command the plugin uses to start the service."""
    return data_dir() / "install.json"
