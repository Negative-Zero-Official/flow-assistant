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
    assert r["jsonRPCAction"] == {"method": "start_and_ask", "parameters": ["timer 10m", "", ""]}


class FakeService:
    """Minimal stand-in for the service's HTTP API; records what the plugin posts."""

    def __init__(self, localappdata):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        posts = self.posts = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                posts.append((self.path, body))
                reply = {"ok": True}
                if self.path == "/models":
                    reply = {"ok": True, "default": "qwen3.5:latest", "default_think": "auto", "models": [
                        {"name": "qwen3.5:4b", "size": 3_400_000_000, "parameter_size": "4.7B"},
                        {"name": "qwen3.5:latest", "size": 6_600_000_000, "parameter_size": "9.7B"}]}
                elif self.path == "/preview":
                    reply = {"ok": True, "interpretation": None}
                data = json.dumps(reply).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        data = localappdata / "FlowAssistant"
        data.mkdir(exist_ok=True)
        (data / "service.json").write_text(json.dumps({"port": self.httpd.server_port, "token": "t"}))

    def close(self):
        self.httpd.shutdown()


def query_with(i, text, settings):
    q = query(i, text)
    q["params"][1] = settings
    return q


def test_settings_reach_the_service(tmp_path):
    svc = FakeService(tmp_path)
    try:
        out = run_plugin([query_with(1, "timer 10m", {"model": " qwen3.5:4b ", "think": "On"})], tmp_path)
        action = out[1]["result"]["result"][0]["jsonRPCAction"]
        assert action == {"method": "ask", "parameters": ["timer 10m", "qwen3.5:4b", "on"]}
        run_plugin([{"jsonrpc": "2.0", "id": 2, "method": "ask", "params": [action["parameters"]]}], tmp_path)
        assert ("/ask", {"query": "timer 10m", "model": "qwen3.5:4b", "think": "on"}) in svc.posts
        # empty settings: nothing extra is sent, so the service uses config.toml
        run_plugin([{"jsonrpc": "2.0", "id": 3, "method": "ask", "params": [["hi", "", ""]]}], tmp_path)
        assert ("/ask", {"query": "hi"}) in svc.posts
    finally:
        svc.close()


def test_model_picker(tmp_path):
    svc = FakeService(tmp_path)
    try:
        out = run_plugin([query_with(1, "model", {"model": "qwen3.5:4b", "think": "Auto"})], tmp_path)
    finally:
        svc.close()
    results = {r["title"]: r for r in out[1]["result"]["result"]}
    assert set(results) == {"qwen3.5:4b  ✓", "qwen3.5:latest"}
    assert results["qwen3.5:4b  ✓"]["settingsChange"] == {"model": "qwen3.5:4b"}
    # picking the config default clears the override
    assert results["qwen3.5:latest"]["settingsChange"] == {"model": ""}
    assert "config.toml default" in results["qwen3.5:latest"]["subTitle"]


def test_thinking_picker_needs_no_service(tmp_path):
    out = run_plugin([query_with(1, "thinking", {"think": "Off"})], tmp_path)
    results = out[1]["result"]["result"]
    assert [r["settingsChange"] for r in results] == [{"think": "Auto"}, {"think": "On"}, {"think": "Off"}]
    assert results[2]["title"] == "Thinking: Off  ✓"
