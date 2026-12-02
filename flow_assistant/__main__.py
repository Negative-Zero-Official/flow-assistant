"""Command line.

  python -m flow_assistant                 run the service (use pythonw for no console window)
  python -m flow_assistant --console       run the service with logs on the console
  python -m flow_assistant ask "..."       send a request to the running service (for testing)
  python -m flow_assistant status          show whether the service is running
"""

import argparse
import json
import sys
import urllib.error
import urllib.request

from . import paths


def _service() -> dict:
    return json.loads(paths.service_file().read_text(encoding="utf-8"))


def _post(path: str, payload: dict) -> dict:
    svc = _service()
    req = urllib.request.Request(
        f"http://127.0.0.1:{svc['port']}{path}", json.dumps(payload).encode(),
        {"Content-Type": "application/json", "X-Assistant-Token": svc["token"]},
    )
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.load(r)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="flow-assistant")
    parser.add_argument("--console", action="store_true", help="also log to the console")
    sub = parser.add_subparsers(dest="cmd")
    ask = sub.add_parser("ask", help="send a request to the running service")
    ask.add_argument("query", nargs="+")
    sub.add_parser("status", help="check the running service")
    args = parser.parse_args(argv)

    if args.cmd in ("ask", "status"):
        try:
            if args.cmd == "ask":
                print(_post("/ask", {"query": " ".join(args.query)}))
            else:
                svc = _service()
                with urllib.request.urlopen(f"http://127.0.0.1:{svc['port']}/health", timeout=2) as r:
                    print(json.load(r) | {"pid": svc["pid"], "port": svc["port"]})
            return 0
        except (OSError, ValueError, urllib.error.URLError) as exc:
            print(f"Service not reachable: {exc}", file=sys.stderr)
            return 1

    from .app import run
    return run(console=args.console)


if __name__ == "__main__":
    sys.exit(main())
