"""Master volume via the Core Audio API (pycaw). COM is initialised per call so any thread can use it."""

import contextlib

import comtypes
from pycaw.pycaw import AudioUtilities


@contextlib.contextmanager
def _endpoint():
    comtypes.CoInitialize()
    try:
        yield AudioUtilities.GetSpeakers().EndpointVolume
    finally:
        comtypes.CoUninitialize()


def get_volume() -> tuple[int, bool]:
    with _endpoint() as ev:
        return round(ev.GetMasterVolumeLevelScalar() * 100), bool(ev.GetMute())


def set_volume(level: int) -> int:
    level = max(0, min(100, int(level)))
    with _endpoint() as ev:
        ev.SetMasterVolumeLevelScalar(level / 100, None)
        if level > 0 and ev.GetMute():
            ev.SetMute(0, None)
    return level


def set_mute(muted: bool) -> None:
    with _endpoint() as ev:
        ev.SetMute(1 if muted else 0, None)
