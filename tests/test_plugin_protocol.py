"""Drive plugin/main.py the way Flow Launcher's Python_v2 host does: newline-delimited JSON-RPC over stdio."""

import json
import os
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1] / "plugin" / "main.py"


def run_plugin(messages, localappdata):
    env = dict(os.environ, LOCALAPPDATA=str(localappdata))
    stdin = "".join(json.dumps(m) + "\n" for m in messages)
    proc = subprocess.run([sys.executable, str(PLUGIN)], input=stdin.encode(), capture_output=True,
                          env=env, timeout=20)
    assert proc.stderr == b"", proc.stderr  # Flow treats stderr output as a plugin crash
    return {r["id"]: r for r in map(json.loads, proc.stdout.decode().splitlines()) if "id" in r}


def query(i, text):
    return {"jsonrpc": "2.0", "id": i, "method": "query",
            "params": [{"search": text, "rawQuery": f"assistant {text}", "actionKeyword": "assistant"}, {}]}


def test_initialize_and_queries_without_service(tmp_path):
    out = run_plugin([
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": [{"currentPluginMetadata": {}}]},
        query(2, ""),
        query(3, "set a timer for 5 minutes"),
        {"jsonrpc": "2.0", "id": 4, "method": "nope", "params": []},
        {"jsonrpc": "2.0", "method": "$/cancelRequest", "params": {"id": 3}},
    ], tmp_path)
    assert out[1]["result"] == {}
    assert out[2]["result"]["result"][0]["title"] == "Ask the assistant…"
    not_installed = out[3]["result"]["result"][0]
    assert not_installed["title"] == "Assistant service isn't installed"
    assert out[4]["error"]["code"] == -32601


def test_offers_to_start_when_installed_but_not_running(tmp_path):
    data = tmp_path / "FlowAssistant"
    data.mkdir()
    (data / "install.json").write_text(json.dumps({"command": ["pythonw.exe", "-m", "flow_assistant"]}))
    out = run_plugin([query(1, "timer 10m")], tmp_path)
    r = out[1]["result"]["result"][0]
    assert r["title"] == "Assistant service isn't running"
    assert r["jsonRPCAction"] == {"method": "start_and_ask", "parameters": ["timer 10m"]}
