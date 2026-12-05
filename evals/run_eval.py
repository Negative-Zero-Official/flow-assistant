"""Evaluate models on evals/cases.jsonl: tool choice + resolved arguments, latency, cold load, VRAM.

Usage (from the project folder, with the venv):
  .venv\\Scripts\\python evals\\run_eval.py                       # models from [eval] in config, think off+on+auto
  .venv\\Scripts\\python evals\\run_eval.py --models qwen3.5:4b --think off --limit 10

--think auto decides per case with the service's own rule (decide_think and the [think_auto] settings in
config), so the "auto" row is a real run, not a mix of the on and off rows.

Each case runs through the same system prompt, tool schemas and argument resolution as the service,
against a fixed reference time (Wed 2 Dec 2026, 16:00 local) and a seeded schedule/to-do list, so
results are comparable across runs. Results are printed as a table and saved to evals/results/.
"""

import argparse
import dataclasses
import copy
import json
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fermi import config as config_mod  # noqa: E402
from fermi import prompts, timeparse  # noqa: E402
from fermi.llm import OllamaClient, OllamaError  # noqa: E402
from fermi.orchestrator import build_plan, decide_think, parse_tool_calls  # noqa: E402
from fermi.scheduler import Scheduler  # noqa: E402
from fermi.tools import ToolContext, load_registry  # noqa: E402

REF = datetime(2026, 12, 2, 16, 0, tzinfo=timeparse.local_tz())
READ_ONLY_OK = {"answer"}  # tools that don't count as "doing something" for none/clarify cases


# ---- environment --------------------------------------------------------------------------------

def make_context(tmp: Path, cfg: config_mod.Config) -> ToolContext:
    raw = copy.deepcopy(cfg.raw)
    raw["paths"] = {"notes": str(tmp / "notes.md"), "todos": str(tmp / "todos.json")}
    (tmp / "todos.json").write_text(json.dumps([
        {"id": 1, "text": "file taxes", "done": False}, {"id": 2, "text": "call the bank", "done": False},
    ]), encoding="utf-8")
    sched = Scheduler(tmp / "eval.db", on_fire=lambda *a: None, on_missed=lambda items: None)
    if not sched.pending():
        sched.add("timer", REF + timedelta(minutes=10), "tea")
        sched.add("timer", REF + timedelta(minutes=25), "pasta")
        sched.add("alarm", (REF + timedelta(days=1)).replace(hour=6, minute=30), "gym")
    return ToolContext(now=REF, config=config_mod.Config(raw, None), scheduler=sched)


class VramSampler:
    """Polls nvidia-smi for used memory; reports the peak."""

    def __init__(self, interval: float = 0.5):
        self.interval = interval
        self.peak = 0
        self._stop = threading.Event()
        self._thread = None

    @staticmethod
    def used_mib() -> int:
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=5)
            return int(out.stdout.strip().splitlines()[0])
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            return 0

    def __enter__(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _run(self):
        while not self._stop.is_set():
            self.peak = max(self.peak, self.used_mib())
            self._stop.wait(self.interval)

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()


# ---- running one case -------------------------------------------------------------------------

def run_case(llm: OllamaClient, model: str, think: bool, case: dict, registry, ctx, cfg) -> dict:
    messages = [
        {"role": "system", "content": prompts.system_prompt(REF, timeparse.local_tz().key, registry.names())},
        {"role": "user", "content": case["q"]},
    ]
    t0 = time.perf_counter()
    retries = 0
    while True:  # one retry on a retryable Ollama error, same as the service
        content, tool_calls, stats = "", [], {}
        try:
            for ev in llm.chat_stream(model=model, messages=messages, tools=registry.schemas(), think=think,
                                      keep_alive=300, num_ctx=cfg.num_ctx):
                if ev.kind == "content":
                    content += ev.text
                elif ev.kind == "tool_calls":
                    tool_calls += ev.tool_calls
                elif ev.kind == "done":
                    stats = ev.stats
            break
        except OllamaError as exc:
            if exc.retryable and not retries:
                retries += 1
                continue
            return {"id": case["id"], "ok": False, "why": f"ollama error: {exc}",
                    "latency": time.perf_counter() - t0, "retries": retries, "think": think}
    latency = time.perf_counter() - t0
    calls = parse_tool_calls(tool_calls)
    plan = build_plan(calls, registry, ctx)
    ok, why = score(case, calls, plan, content)
    return {"id": case["id"], "ok": ok, "why": why, "latency": latency, "retries": retries, "think": think,
            "eval_tokens": stats.get("eval_count", 0), "calls": [[n, a] for n, a in calls],
            "content": content[:300]}


def score(case: dict, calls, plan, content: str) -> tuple[bool, str]:
    expectations = case.get("expect_any") or [case["expect"]]
    reasons = []
    for exp in expectations:
        ok, why = _score_one(exp, calls, plan, content)
        if ok:
            return True, ""
        reasons.append(why)
    return False, reasons[0]


def _describe_calls(calls) -> str:
    return ", ".join(f"{n}({json.dumps(a, ensure_ascii=False)})" for n, a in calls) or "no tool call"


def _score_one(exp, calls, plan, content: str) -> tuple[bool, str]:
    acting = [c for c in calls if c[0] not in READ_ONLY_OK]
    answer_text = " ".join(str(a.get("text", "")) for n, a in calls if n == "answer" and isinstance(a, dict))
    text = (content + " " + answer_text).strip()
    if exp == "clarify":
        if acting:
            return False, f"acted instead of asking: {_describe_calls(calls)}"
        return ("?" in text), ("" if "?" in text else f"no question asked: {text[:80]!r}")
    if exp in ("none", "answer"):
        return (not acting), ("" if not acting else f"unexpected action: {_describe_calls(calls)}")

    want = Counter(e["tool"] for e in exp)
    got = Counter(n for n, _ in calls if not (n == "answer" and "answer" not in want))
    if want != got:
        return False, f"expected {dict(want)}, got {_describe_calls(calls)}"
    items = [p for p in plan if not (p.tool == "answer" and "answer" not in want)]
    used = set()
    for e in exp:
        candidates = [i for i, p in enumerate(items) if p.tool == e["tool"] and i not in used]
        errors = []
        for i in candidates:
            err = _check_args(e, items[i])
            if err is None:
                used.add(i)
                break
            errors.append(err)
        else:
            return False, errors[0] if errors else f"missing {e['tool']}"
    return True, ""


def _check_args(e: dict, item) -> str | None:
    if item.error:
        return f"{item.tool}: {item.error}"
    args = item.args if item.args is not None else (item.raw_args or {})
    if item.choices:  # ambiguous: pass if the right option is among the ones offered to the user
        errs = [_check_args(e, dataclasses.replace(item, choices=[], args=a)) for _, a in item.choices]
        return None if None in errs else errs[0]
    for key, want in e.get("eq", {}).items():
        got = args.get(key)
        if got != want:
            return f"{item.tool}.{key}: expected {want!r}, got {got!r}"
    for key, sub in e.get("contains", {}).items():
        got = str(args.get(key, ""))
        if sub.lower() not in got.lower():
            return f"{item.tool}.{key}: expected to contain {sub!r}, got {got!r}"
    for key, bound in e.get("lt", {}).items():
        got = args.get(key)
        if not isinstance(got, (int, float)) or got >= bound:
            return f"{item.tool}.{key}: expected < {bound}, got {got!r}"
    if "at" in e:
        day_off, clock = e["at"].split()
        want = (REF + timedelta(days=int(day_off))).date(), clock
        got_dt = datetime.fromisoformat(args["at"])
        got = got_dt.date(), got_dt.strftime("%H:%M")
        if got != want:
            return f"{item.tool}.at: expected {want[0]} {want[1]}, got {got[0]} {got[1]} (from {args.get('time')!r})"
    return None


# ---- per-model measurements ----------------------------------------------------------------------

def measure_cold_load(llm: OllamaClient, model: str, num_ctx: int, runs: int) -> dict:
    loads, firsts = [], []
    for _ in range(runs):
        llm.unload(model)
        time.sleep(2)
        t0 = time.perf_counter()
        first = None
        stats = {}
        for ev in llm.chat_stream(model=model, messages=[{"role": "user", "content": "hi"}], tools=None,
                                  think=False, keep_alive=0, num_ctx=num_ctx):
            if first is None and ev.kind != "done":
                first = time.perf_counter() - t0
            if ev.kind == "done":
                stats = ev.stats
        loads.append(stats.get("load_duration", 0) / 1e9)
        firsts.append(first or time.perf_counter() - t0)
    return {"load_s": statistics.median(loads), "first_token_s": statistics.median(firsts)}


def p90(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, int(round(0.9 * (len(s) - 1))))]


def main() -> int:
    cfg = config_mod.load(create=False)
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=cfg.get("eval", "models", [cfg.model]))
    ap.add_argument("--think", nargs="+", choices=["off", "on", "auto"], default=["off", "on", "auto"])
    ap.add_argument("--cases", default=str(ROOT / "evals" / "cases.jsonl"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--cold-runs", type=int, default=3)
    args = ap.parse_args()

    cases = [json.loads(line) for line in Path(args.cases).read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.limit:
        cases = cases[: args.limit]
    registry = load_registry()
    llm = OllamaClient(cfg.ollama_url, timeout=cfg.request_timeout)
    available = set(llm.available_models())
    for m in llm.loaded_models():
        llm.unload(m["name"])
    time.sleep(2)
    baseline = VramSampler.used_mib()
    print(f"{len(cases)} cases · models {args.models} · think {args.think} · num_ctx {cfg.num_ctx} · "
          f"baseline VRAM {baseline} MiB", flush=True)

    rows, details = [], {}
    for model in args.models:
        if model not in available:
            print(f"!! {model} isn't installed (ollama pull {model}); skipping", flush=True)
            continue
        cold = measure_cold_load(llm, model, cfg.num_ctx, args.cold_runs)
        print(f"{model}: cold load {cold['load_s']:.2f}s, first token {cold['first_token_s']:.2f}s", flush=True)
        for think_mode in args.think:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                ctx = make_context(Path(tmp), cfg)
                results = []
                with VramSampler() as vram:
                    for i, case in enumerate(cases, 1):
                        think = decide_think(case["q"], cfg, think_mode)
                        r = run_case(llm, model, think, case, registry, ctx, cfg)
                        results.append(r)
                        mark = "✓" if r["ok"] else "✗"
                        shown = f"auto:{'on' if think else 'off'}" if think_mode == "auto" else think_mode
                        print(f"  [{model} think={shown}] {i:>2}/{len(cases)} {mark} {case['id']:<22} "
                              f"{r['latency']:5.2f}s {r['why']}", flush=True)
                    ps = {m["name"]: m for m in llm.loaded_models()}
                ctx.scheduler.stop()
            lat = [r["latency"] for r in results]
            row = {
                "model": model, "think": think_mode,
                "accuracy": sum(r["ok"] for r in results) / len(results),
                "passed": sum(r["ok"] for r in results), "total": len(results),
                "median_s": statistics.median(lat), "p90_s": p90(lat),
                "cold_load_s": cold["load_s"], "cold_first_token_s": cold["first_token_s"],
                "vram_ollama_gb": ps.get(model, {}).get("size_vram", 0) / 2**30,
                "vram_peak_delta_gb": max(0, vram.peak - baseline) / 1024,
                "mean_tokens": statistics.mean(r.get("eval_tokens", 0) for r in results),
                "thinking_cases": sum(r["think"] for r in results),
            }
            rows.append(row)
            details[f"{model}|{think_mode}"] = results
        llm.unload(model)
        time.sleep(2)

    print()
    w = max([18] + [len(r["model"]) + 2 for r in rows])
    header = (f"{'model':<{w}}{'think':<7}{'accuracy':>10}{'median':>9}{'p90':>8}{'cold load':>11}"
              f"{'VRAM (ollama)':>15}{'VRAM peak Δ':>13}{'tokens':>8}")
    print(header)
    print("-" * len(header))
    for r in rows:
        print(f"{r['model']:<{w}}{r['think']:<7}{r['passed']:>4}/{r['total']:<2} {r['accuracy']:>4.0%}"
              f"{r['median_s']:>8.2f}s{r['p90_s']:>7.2f}s{r['cold_load_s']:>10.2f}s"
              f"{r['vram_ollama_gb']:>13.2f} GB{r['vram_peak_delta_gb']:>10.2f} GB{r['mean_tokens']:>8.0f}")

    out_dir = ROOT / "evals" / "results"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"eval-{datetime.now():%Y%m%d-%H%M%S}.json"
    for r in rows:
        if r["think"] == "auto":
            print(f"{r['model']} auto: thinking on for {r['thinking_cases']} of {r['total']} cases")

    out.write_text(json.dumps({"reference_time": REF.isoformat(), "num_ctx": cfg.num_ctx,
                               "think_auto": cfg.raw.get("think_auto", {}), "rows": rows,
                               "details": details}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
