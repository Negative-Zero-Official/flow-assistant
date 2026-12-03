import subprocess

import httpx
import psutil

from .base import Tool, ToolContext


def gpu_status() -> str:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        name, util, used, total, temp = [x.strip() for x in out.stdout.strip().splitlines()[0].split(",")]
        return f"GPU {name}: {util}% · VRAM {int(used) / 1024:.1f}/{int(total) / 1024:.1f} GB · {temp}°C"
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return "GPU: nvidia-smi not available"


def ollama_status(base_url: str) -> str:
    try:
        models = httpx.get(f"{base_url}/api/ps", timeout=2).json().get("models", [])
    except (httpx.HTTPError, ValueError):
        return "Ollama: not reachable"
    if not models:
        return "Ollama: no model loaded"
    return "Ollama: " + ", ".join(f"{m['name']} ({m.get('size_vram', 0) / 2**30:.1f} GB VRAM)" for m in models)


class SystemStatus(Tool):
    name = "system_status"
    description = "Show CPU, RAM, GPU/VRAM usage and whether an AI model is loaded."
    requires_confirmation = False

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return "Show system status"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        cpu = psutil.cpu_percent(interval=0.3)
        mem = psutil.virtual_memory()
        return "\n".join([
            f"CPU {cpu:.0f}%",
            f"RAM {mem.used / 2**30:.1f}/{mem.total / 2**30:.1f} GB ({mem.percent:.0f}%)",
            gpu_status(),
            ollama_status(ctx.config.ollama_url),
        ])


TOOL = SystemStatus()
