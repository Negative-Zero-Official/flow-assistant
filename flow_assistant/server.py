"""Local HTTP API on 127.0.0.1 (standard library only).

GET  /health            -> {"ok": true, "version": ..., "model": ...}   (no token needed)
POST /ask     {query}   -> {"ok": true, "request_id": n}
POST /ask     {query, model?, think?}  (optional per-request overrides from the plugin's settings)
POST /preview {query}   -> {"ok": true, "interpretation": str | null}
POST /models            -> {"ok": true, "models": [{name, size, parameter_size}], "default": config model}
POST /cancel            -> {"ok": true}

Every POST needs the per-start random token (from service.json) in the X-Assistant-Token header.
Requests carrying an Origin header (i.e. from a web page) or a foreign Host header are rejected,
which blocks cross-site requests and DNS-rebinding attacks from the browser.
"""

import hmac
import json
import logging
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, paths
from .llm import OllamaError

log = logging.getLogger(__name__)

MAX_BODY = 16_384


class AssistantServer:
    def __init__(self, port: int, orchestrator, model_name: str):
        self.port = port
        self.token = secrets.token_urlsafe(24)
        self.orchestrator = orchestrator
        self.model_name = model_name
        self._httpd: ThreadingHTTPServer | None = None

    def start(self) -> None:
        handler = _make_handler(self)
        self._httpd = ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        self._httpd.daemon_threads = True
        threading.Thread(target=self._httpd.serve_forever, name="http", daemon=True).start()
        self._write_service_file()
        log.info("HTTP API listening on 127.0.0.1:%d", self.port)

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
        try:
            data = json.loads(paths.service_file().read_text(encoding="utf-8"))
            if data.get("pid") == os.getpid():
                paths.service_file().unlink()
        except (OSError, ValueError):
            pass

    def _write_service_file(self) -> None:
        info = {"port": self.port, "token": self.token, "pid": os.getpid(), "version": __version__}
        tmp = paths.service_file().with_suffix(".tmp")
        tmp.write_text(json.dumps(info), encoding="utf-8")
        os.replace(tmp, paths.service_file())


def _make_handler(server: AssistantServer):
    allowed_hosts = {f"127.0.0.1:{server.port}", f"localhost:{server.port}"}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "FlowAssistant"

        def log_message(self, fmt, *args):  # route to our logger, quietly
            log.debug("http %s", fmt % args)

        def _send(self, code: int, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _origin_ok(self) -> bool:
            if self.headers.get("Origin") is not None:
                return False
            return self.headers.get("Host", "") in allowed_hosts

        def do_GET(self):
            if not self._origin_ok():
                return self._send(403, {"ok": False, "error": "forbidden"})
            if self.path == "/health":
                return self._send(200, {"ok": True, "version": __version__, "model": server.model_name})
            self._send(404, {"ok": False, "error": "not found"})

        def do_POST(self):
            if not self._origin_ok():
                return self._send(403, {"ok": False, "error": "forbidden"})
            token = self.headers.get("X-Assistant-Token", "")
            if not hmac.compare_digest(token, server.token):
                return self._send(401, {"ok": False, "error": "bad token"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_BODY:
                    return self._send(413, {"ok": False, "error": "too large"})
                data = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, json.JSONDecodeError):
                return self._send(400, {"ok": False, "error": "bad json"})

            orch = server.orchestrator
            query = str(data.get("query", "")).strip()
            if self.path == "/ask":
                if not query:
                    return self._send(400, {"ok": False, "error": "empty query"})
                model = str(data.get("model") or "").strip() or None
                think = str(data.get("think") or "").strip().lower() or None
                return self._send(200, {"ok": True, "request_id": orch.submit(query, model=model, think=think)})
            if self.path == "/models":
                try:
                    models = orch.llm.model_details()
                except OllamaError as exc:
                    return self._send(200, {"ok": False, "error": str(exc)})
                return self._send(200, {"ok": True, "models": models, "default": orch.config.model,
                                        "default_think": orch.config.think})
            if self.path == "/preview":
                try:
                    interp = orch.preview(query) if query else None
                except Exception:
                    log.exception("preview failed")
                    interp = None
                return self._send(200, {"ok": True, "interpretation": interp})
            if self.path == "/cancel":
                orch.cancel()
                return self._send(200, {"ok": True})
            self._send(404, {"ok": False, "error": "not found"})

    return Handler
