"""Flow Launcher plugin (Python_v2 / JSON-RPC 2.0 over stdio): a thin client for the Flow Assistant service.

Flow starts this once and keeps it running. Each line on stdin is a JSON-RPC message; each reply is one
line on stdout. While you type, no model is called: we show one result, with the fast-path
interpretation from the local service as the subtitle when it recognises the command. On Enter, we
let the service take focus (AllowSetForegroundWindow), post the query and tell Flow to hide.

Requires Python 3.14+. This file deliberately uses only old syntax so that older interpreters can still
load it and show a clear "requires Python 3.14+" result instead of failing silently.
"""

import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

MIN_PYTHON = (3, 14)
ICON = "images\\icon.png"
DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "FlowAssistant")
SERVICE_FILE = os.path.join(DATA_DIR, "service.json")
INSTALL_FILE = os.path.join(DATA_DIR, "install.json")
PREVIEW_TIMEOUT = 0.25
ASK_TIMEOUT = 3.0
ASFW_ANY = 0xFFFFFFFF

_out = sys.stdout.buffer


def _setup_logging():
    """stdout carries JSON-RPC only and Flow treats stderr output as a crash, so log to a file."""
    try:
        log_dir = os.path.join(DATA_DIR, "logs")
        os.makedirs(log_dir, exist_ok=True)
        f = open(os.path.join(log_dir, "plugin.log"), "a", encoding="utf-8", buffering=1)
    except OSError:
        f = open(os.devnull, "w")
    sys.stdout = f
    sys.stderr = f


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg)


# ---- talking to Flow --------------------------------------------------------------------

def send(obj):
    _out.write(json.dumps(obj).encode("utf-8") + b"\n")
    _out.flush()


def flow_notify(method, *params):
    """Call a Flow public API method (e.g. ShowMsg) as a JSON-RPC notification."""
    send({"jsonrpc": "2.0", "method": method, "params": list(params)})


def result(title, subtitle="", method=None, params=None, score=100):
    r = {"title": title, "subTitle": subtitle, "icoPath": ICON, "score": score}
    if method:
        r["jsonRPCAction"] = {"method": method, "parameters": params or []}
    return r


# ---- talking to the service ---------------------------------------------------------------

def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def service_post(path, payload, timeout):
    svc = read_json(SERVICE_FILE)
    if not svc:
        raise ConnectionError("service not running")
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (svc["port"], path),
        json.dumps(payload).encode("utf-8"),
        {"Content-Type": "application/json", "X-Assistant-Token": svc["token"]},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def start_service():
    install = read_json(INSTALL_FILE)
    if not install or not install.get("command"):
        raise RuntimeError("Flow Assistant isn't installed. Run scripts\\setup.ps1.")
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(
        install["command"], cwd=DATA_DIR, creationflags=flags, close_fds=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    log("started service: %s" % install["command"])


def allow_focus_handoff():
    try:
        user32 = ctypes.windll.user32
        user32.AllowSetForegroundWindow.argtypes = [ctypes.c_uint32]
        if not user32.AllowSetForegroundWindow(ASFW_ANY):
            log("AllowSetForegroundWindow failed: %d" % ctypes.GetLastError())
    except Exception as exc:  # never block the request on this
        log("AllowSetForegroundWindow error: %r" % exc)


# ---- JSON-RPC methods ---------------------------------------------------------------------

def m_initialize(context=None, *_):
    log("initialize (Python %s)" % sys.version.split()[0])
    return {}


def m_query(query=None, settings=None, *_):
    text = query.get("search", "") if isinstance(query, dict) else str(query or "")
    text = text.strip()

    if sys.version_info < MIN_PYTHON:
        return {"result": [result(
            "Assistant needs Python %d.%d or newer" % MIN_PYTHON,
            "Flow is using Python %s. Set Settings > General > Python path to a 3.14+ pythonw.exe."
            % sys.version.split()[0],
        )]}

    if not text:
        return {"result": [result("Ask the assistant…", "e.g. “timer 10m”, “remind me at 5 to call home”")]}

    try:
        preview = service_post("/preview", {"query": text}, PREVIEW_TIMEOUT)
    except (ConnectionError, urllib.error.URLError, OSError, ValueError):
        if read_json(INSTALL_FILE):
            return {"result": [result(
                "Assistant service isn't running", "Press Enter to start it and send: " + text,
                "start_and_ask", [text])]}
        return {"result": [result("Assistant service isn't installed",
                                  "Run scripts\\setup.ps1 from the flow-assistant folder")]}

    interpretation = preview.get("interpretation")
    subtitle = interpretation or "Press Enter to send to the assistant"
    return {"result": [result("↵ Ask assistant: " + text, subtitle, "ask", [text])]}


def m_ask(text, *_):
    allow_focus_handoff()
    try:
        service_post("/ask", {"query": text}, ASK_TIMEOUT)
    except Exception as exc:
        log("ask failed: %r" % exc)
        flow_notify("ShowMsg", "Assistant", "Couldn't reach the assistant service: %s" % exc, "")
    return {"hide": True}


def m_start_and_ask(text, *_):
    try:
        start_service()
    except Exception as exc:
        log("start failed: %r" % exc)
        flow_notify("ShowMsg", "Assistant", str(exc), "")
        return {"hide": True}
    deadline = time.time() + 15
    while time.time() < deadline:
        time.sleep(0.4)
        try:
            service_post("/preview", {"query": ""}, PREVIEW_TIMEOUT)
            break
        except Exception:
            continue
    return m_ask(text)


def m_context_menu(*_):
    return {"result": []}


def m_noop(*_):
    return None


METHODS = {
    "initialize": m_initialize,
    "query": m_query,
    "ask": m_ask,
    "start_and_ask": m_start_and_ask,
    "context_menu": m_context_menu,
    "close": m_noop,
    "reload_data": m_noop,
}


def normalize_params(method, params):
    if params is None:
        return []
    if isinstance(params, dict):
        return [params]
    # Flow passes a result's action parameters as a single positional argument (the list itself).
    if method not in ("initialize", "query", "context_menu") and len(params) == 1 and isinstance(params[0], list):
        return params[0]
    return params


def main():
    _setup_logging()
    stdin = sys.stdin.buffer
    while True:
        raw = stdin.readline()
        if not raw:
            break
        try:
            msg = json.loads(raw)
        except ValueError:
            log("bad json: %r" % raw[:200])
            continue
        method = msg.get("method")
        if method is None:
            continue  # a response to one of our notifications
        has_id = "id" in msg
        fn = METHODS.get(method)
        if fn is None:
            if has_id:
                send({"jsonrpc": "2.0", "id": msg["id"],
                      "error": {"code": -32601, "message": "method not found: %s" % method}})
            continue
        try:
            value = fn(*normalize_params(method, msg.get("params")))
            if has_id:
                send({"jsonrpc": "2.0", "id": msg["id"], "result": value})
        except Exception as exc:
            log("error in %s: %r" % (method, exc))
            if has_id:
                send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32603, "message": str(exc)}})


if __name__ == "__main__":
    main()
