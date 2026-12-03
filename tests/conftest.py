import copy
from datetime import datetime

import pytest

from fermi import config as config_mod
from fermi import timeparse
from fermi.scheduler import Scheduler
from fermi.tools import ToolContext, load_registry

# Fixed reference time for deterministic previews: Wednesday 2 December 2026, 16:05 local.
NOW = datetime(2026, 12, 2, 16, 5, tzinfo=timeparse.local_tz())


@pytest.fixture(scope="session")
def registry():
    return load_registry()


@pytest.fixture
def cfg(tmp_path):
    base = config_mod.load(create=False)
    raw = copy.deepcopy(base.raw)
    raw["paths"] = {"notes": str(tmp_path / "notes.md"), "todos": str(tmp_path / "todos.json")}
    raw["folders"] = {"projects": str(tmp_path)}
    raw["apps"] = {"music": "Spotify"}
    return config_mod.Config(raw, None)


@pytest.fixture
def scheduler(tmp_path):
    return Scheduler(tmp_path / "db.sqlite", on_fire=lambda *a: None, on_missed=lambda items: None)


@pytest.fixture
def ctx(cfg, scheduler):
    return ToolContext(now=NOW, config=cfg, scheduler=scheduler)
