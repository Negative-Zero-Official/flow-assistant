import threading
from datetime import timedelta

from flow_assistant import timeparse
from flow_assistant.scheduler import Scheduler


def test_fires_due_item(tmp_path):
    fired = []
    done = threading.Event()

    def on_fire(item, lateness):
        fired.append(item)
        done.set()

    s = Scheduler(tmp_path / "db.sqlite", on_fire=on_fire, on_missed=lambda items: None)
    s.start()
    try:
        s.add("timer", timeparse.now() + timedelta(seconds=0.3), "tea")
        assert done.wait(3)
    finally:
        s.stop()
    assert fired[0].label == "tea"
    assert s.pending() == []


def test_reports_missed_on_startup(tmp_path):
    db = tmp_path / "db.sqlite"
    s1 = Scheduler(db, on_fire=lambda *a: None, on_missed=lambda items: None)
    s1.add("alarm", timeparse.now() - timedelta(hours=1), "old")
    s1.add("alarm", timeparse.now() + timedelta(hours=1), "future")

    missed = []
    s2 = Scheduler(db, on_fire=lambda *a: None, on_missed=missed.extend)
    s2.start()
    s2.stop()
    assert [i.label for i in missed] == ["old"]
    assert [i.label for i in s2.pending()] == ["future"]


def test_cancel(tmp_path):
    s = Scheduler(tmp_path / "db.sqlite", on_fire=lambda *a: None, on_missed=lambda items: None)
    item = s.add("timer", timeparse.now() + timedelta(minutes=5))
    assert s.cancel(item.id)
    assert not s.cancel(item.id)
    assert s.pending() == []
