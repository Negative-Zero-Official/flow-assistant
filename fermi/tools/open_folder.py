import os
import winreg
from pathlib import Path

from rapidfuzz import fuzz, process

from .. import paths
from .base import Tool, ToolChoice, ToolContext, ToolError

_SHELL_FOLDERS = {  # value names under Explorer\User Shell Folders
    "desktop": "Desktop",
    "documents": "Personal",
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "pictures": "My Pictures",
    "music": "My Music",
    "videos": "My Video",
}
_SYNONYMS = {"docs": "documents", "my documents": "documents", "download": "downloads", "photos": "pictures",
             "images": "pictures", "movies": "videos", "video": "videos", "home": "home folder",
             "user": "home folder", "user folder": "home folder", "startup": "startup folder"}


def _shell_folder(value_name: str) -> Path | None:
    try:
        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            raw, _ = winreg.QueryValueEx(k, value_name)
        return Path(os.path.expandvars(raw))
    except OSError:
        return None


def known_folders(config) -> dict[str, Path]:
    folders: dict[str, Path] = {}
    for name, value in _SHELL_FOLDERS.items():
        p = _shell_folder(value)
        if p:
            folders[name] = p
    home = Path.home()
    folders.setdefault("downloads", home / "Downloads")
    folders.update({
        "home folder": home,
        "appdata": Path(os.environ.get("APPDATA", home)),
        "local appdata": Path(os.environ.get("LOCALAPPDATA", home)),
        "temp": Path(os.environ.get("TEMP", home)),
        "startup folder": Path(os.environ.get("APPDATA", home)) / r"Microsoft\Windows\Start Menu\Programs\Startup",
        "fermi data": paths.data_dir(),
        "assistant data": paths.data_dir(),
    })
    notes = config.expand_path("paths", "notes")
    folders["notes"] = notes.parent
    for alias, value in (config.raw.get("folders") or {}).items():
        folders[alias.lower()] = Path(os.path.expandvars(str(value))).expanduser()
    return folders


class OpenFolder(Tool):
    name = "open_folder"
    description = "Open a folder in File Explorer: a known folder (Downloads, Documents, Desktop...) or a path."
    parameters = {
        "type": "object",
        "properties": {"folder": {"type": "string", "description": "Folder name or full path."}},
        "required": ["folder"],
    }

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        raw = args["folder"].strip().strip('"')
        direct = Path(os.path.expandvars(raw)).expanduser()
        if direct.is_absolute():
            if not direct.is_dir():
                raise ToolError(f"folder not found: {direct}")
            return {"folder": raw, "path": str(direct), "name": direct.name or str(direct)}

        folders = known_folders(ctx.config)
        q = raw.lower().removeprefix("my ").removesuffix(" folder").strip()
        q = _SYNONYMS.get(q, q)
        if q in folders:
            return {"folder": raw, "path": str(folders[q]), "name": q}
        matches = process.extract(q, list(folders), scorer=fuzz.WRatio, limit=4)
        good = [m for m in matches if m[1] >= 80]
        if len(good) == 1 or (good and good[0][1] - good[1][1] >= 8):
            name = good[0][0]
            return {"folder": raw, "path": str(folders[name]), "name": name}
        if good:
            raise ToolChoice(f"Which folder did you mean by “{raw}”?",
                             [(f"{n} — {folders[n]}", {"folder": raw, "path": str(folders[n]), "name": n})
                              for n, _s, _i in good])
        raise ToolError(f"unknown folder “{raw}”. Add an alias under [folders] in the config.")

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return f"Open folder {args['name'].title() if args['name'].islower() else args['name']} — {args['path']}"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        path = Path(args["path"])
        if not path.is_dir():
            raise RuntimeError(f"{path} doesn't exist")
        os.startfile(path)
        return f"Opened {path}"


TOOL = OpenFolder()
