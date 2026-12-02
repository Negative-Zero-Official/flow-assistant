"""Windows toast notifications. Independent of Ollama, so alarms work with the model unloaded."""

import logging
import winreg

from windows_toasts import (
    AudioSource,
    InteractableWindowsToaster,
    Toast,
    ToastAudio,
    ToastScenario,
    ToastSystemButton,
    ToastSystemButtonAction,
)

from . import APP_NAME, AUMID, paths

log = logging.getLogger(__name__)

_AUMID_KEY = rf"Software\Classes\AppUserModelId\{AUMID}"


def register_aumid() -> None:
    """Give toasts our name and icon (per-user registry key; no admin needed)."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _AUMID_KEY) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        if paths.ICON_PATH.exists():
            winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(paths.ICON_PATH))


def unregister_aumid() -> None:
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _AUMID_KEY)
    except FileNotFoundError:
        pass


class Notifier:
    """Thread-safe facade. WinRT toaster objects belong to the thread that created them, so when a
    `dispatch` function is given (the app passes one that hops to the Qt GUI thread), every toast is
    shown from that thread. Without it (tests, CLI tools), toasts are shown on the calling thread."""

    def __init__(self, dispatch=None) -> None:
        self._dispatch = dispatch
        try:
            register_aumid()
            self._toaster = InteractableWindowsToaster(APP_NAME, notifierAUMID=AUMID)
        except Exception:
            log.exception("AUMID registration failed; falling back to the default toaster identity")
            self._toaster = InteractableWindowsToaster(APP_NAME)

    def info(self, title: str, body: str = "") -> None:
        """Short confirmation (default, quiet-ish sound)."""
        self._show(Toast([title, body] if body else [title], audio=ToastAudio(AudioSource.Default)))

    def alarm(self, title: str, body: str = "") -> None:
        """Alarm/timer: looping alarm sound, stays on screen until dismissed."""
        toast = Toast(
            [title, body] if body else [title],
            audio=ToastAudio(AudioSource.Alarm, looping=True),
            scenario=ToastScenario.Alarm,
            actions=[ToastSystemButton(ToastSystemButtonAction.Dismiss)],
        )
        self._show(toast)

    def reminder(self, title: str, body: str = "") -> None:
        toast = Toast(
            [title, body] if body else [title],
            audio=ToastAudio(AudioSource.Reminder),
            scenario=ToastScenario.Reminder,
            actions=[ToastSystemButton(ToastSystemButtonAction.Dismiss)],
        )
        self._show(toast)

    def error(self, title: str, body: str = "") -> None:
        self._show(Toast([title, body] if body else [title]))

    def _show(self, toast: Toast) -> None:
        if self._dispatch is not None:
            self._dispatch(lambda: self._show_now(toast))
        else:
            self._show_now(toast)

    def _show_now(self, toast: Toast) -> None:
        try:
            self._toaster.show_toast(toast)
        except Exception:
            log.exception("Toast failed: %s", toast.text_fields)
