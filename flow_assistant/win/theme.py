"""The user's Windows accent colour, in the shade Windows itself uses on dark surfaces."""

import logging
import winreg

log = logging.getLogger(__name__)

DEFAULT_ACCENT = "#60CDFF"  # Windows 11's default blue, "light 2" shade


def accent_color() -> str:
    """Return the accent as '#RRGGBB'.

    AccentPalette holds eight RGBA swatches from lightest to darkest; dark-mode controls (accent buttons,
    focus underlines) use the second one, "light 2".
    """
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent") as key:
            palette, _ = winreg.QueryValueEx(key, "AccentPalette")
        r, g, b = palette[4:7]
        return f"#{r:02X}{g:02X}{b:02X}"
    except (OSError, ValueError, TypeError) as exc:
        log.debug("accent colour unavailable (%s); using default", exc)
        return DEFAULT_ACCENT
