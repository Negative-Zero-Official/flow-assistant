# Fermi

A local assistant for Windows, triggered from [Flow Launcher](https://www.flowlauncher.com/) and powered by
[Ollama](https://ollama.com/). Type `fermi <request>` and press Enter. A small panel shows what the model is
doing, previews the exact actions with the times already worked out, and runs them only after you press Enter
again. Nothing leaves your machine.

```
fermi set a 10 minute pasta timer and open spotify
  → Set timer — 10 min, ends 4:15 PM today (Wed 2 Dec) — “pasta”
  → Open Spotify
  Enter to run both · Esc to cancel
```

## Contents

- [Requirements](#requirements)
- [Install](#install)
- [Using it](#using-it)
- [What it can do](#what-it-can-do)
- [Configuration](#configuration)
- [Choosing a model](#choosing-a-model)
- [Adding a tool](#adding-a-tool)
- [How it works](#how-it-works)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [Uninstall](#uninstall)

## Requirements

- Windows 10 or 11
- Python 3.14 or newer
- [Ollama](https://ollama.com/download) with a model that supports tool calling. The default is `qwen3.5:latest`
  (the 9B model, about 5.5 GB of video memory with the default settings; see [Choosing a model](#choosing-a-model)):
  ```powershell
  ollama pull qwen3.5:latest
  ```
- Flow Launcher set to use Python 3.14 or newer (Settings → General → Python Path). Flow's built-in embedded
  Python is older and is not supported.

## Install

From the project folder:

```powershell
.\scripts\setup.ps1
```

This:

1. creates a virtual environment in `.venv` and installs the service into it;
2. links `plugin\` into Flow Launcher's plugin folder;
3. adds the service to your Windows startup (`-NoAutostart` to skip);
4. starts the service (`-NoStart` to skip).

Restart Flow Launcher once afterwards so it picks up the plugin. Then try `fermi set a timer for 1 minute`.

Use `-Python <path>` if `py -3.14` doesn't find the Python you want.

## Using it

Type `fermi` followed by your request in Flow Launcher.

- **While typing**, nothing is sent to the model. If the request is simple enough to understand without one
  (for example `timer 10 min`, `volume 30`, `open spotify`), the result's subtitle shows the interpretation.
- **Press Enter** to send it. The Fermi panel opens at the top of the screen.

The panel shows:

| What | When |
| --- | --- |
| Status and an elapsed timer | Always: "Loading model into GPU…", "Thinking…", "Running set_timer…", "Done", or the error |
| The model's thinking (dimmed) | When thinking is on. `Ctrl+T` collapses or expands it |
| The plan | One line per action, with times, apps and values already resolved. `Ctrl+D` shows the raw tool calls |
| A question | If your request was ambiguous: type the answer and press Enter |
| A numbered list | If something matched several things (two timers, two apps): press the number |
| An answer | For questions and read-only tools (calculations, the to-do list, system status). `Ctrl+C` copies it |

Keys in the panel:

- **Enter** confirms (or sends your reply).
- **Esc** cancels at any point, including while the model is still loading or generating.
- **Ctrl+C** copies the answer.

After an action runs, the panel closes and a Windows notification confirms what happened.

### What needs confirmation

- Anything that changes something (timers, opening apps, volume, notes, power) waits for Enter. Several actions in
  one request are confirmed together.
- Read-only tools (calculate, list timers, to-do list, system status) run straight away.
- Power actions (lock, sleep, restart, shut down) also show a countdown after you confirm. Esc cancels it, Enter
  runs it immediately.
- You can skip confirmation for specific tools with `auto_confirm` in the config.

### Timers, alarms and reminders

Times are worked out by the service, not by the model. The model passes your words through ("tomorrow at 9",
"in an hour and a half") and the plan shows the exact result before anything is set. Some rules:

- A bare hour means the next time it comes round: at 4 PM, "at 5" is 5 PM today; at 8 PM it is 5 AM tomorrow.
- With a day given, 7–12 are taken as written and 1–6 as afternoon ("friday at 3" is 3 PM).
- "morning" is 9 AM, "afternoon" 3 PM, "evening" 6 PM, "tonight" 8 PM.
- Alarms play a looping alarm sound until dismissed. Timers and reminders use a shorter sound.
- Everything is stored in SQLite and survives restarts. If the service was off when something was due, you get
  one notification listing what was missed.

## What it can do

| Tool | Example | Confirm |
| --- | --- | --- |
| `set_timer` | "pasta timer 9 minutes" | yes |
| `set_alarm` | "wake me at 6:30 tomorrow" | yes |
| `set_reminder` | "remind me on friday at 6pm to book tickets" | yes |
| `list_scheduled` | "what timers do I have?" | no |
| `cancel_scheduled` | "cancel the pasta timer", "cancel all alarms" | yes |
| `open_app` | "open spotify" (matches the Start menu, with typo tolerance) | yes |
| `open_folder` | "open downloads", "open D:\Projects" | yes |
| `open_url` | "go to github.com" | yes |
| `web_search` | "search youtube for lofi" (google, duckduckgo, bing, youtube, wikipedia, github) | yes |
| `set_volume`, `change_volume`, `mute`, `unmute` | "volume 30", "turn it down a bit" | yes |
| `media_control` | "next song", "pause" | yes |
| `system_status` | "how much VRAM is in use?" (CPU, memory, GPU, loaded models) | no |
| `power` | "lock", "sleep", "restart", "shut down" | yes + countdown |
| `note_add` | "note that the wifi password is on the router" | yes |
| `todo_add`, `todo_list`, `todo_done` | "add renew passport to my todo list" | add/done: yes |
| `copy_to_clipboard` | "copy 'see you tomorrow' to the clipboard" | yes |
| `calculate` | "17.5% of 2,340", "sqrt(2)*3" | no |
| `answer` | plain questions, shown as an unverified model reply | no |

Arithmetic always goes through `calculate` so the numbers are exact. For facts that may have changed, the model is
told to prefer `web_search`, and direct answers are labelled "Model reply — unverified".

## Configuration

### Model and thinking, from Flow Launcher

The quickest way to change the model or thinking mode is inside Flow Launcher. Changes apply to your next
request, with no restart.

- **Type `fermi model`** to list your installed Ollama models. The one in use has a ✓. Press Enter on
  another to switch.
- **Type `fermi thinking`** to choose Auto, On or Off.
- **Or use Flow's settings page:** Settings → Plugins → Fermi has a Model field and a Thinking dropdown.

Leaving the Model field empty uses the model in `config.toml`. Picking that model in `fermi model` empties
the field again.

These two settings apply to requests from Flow. Everything else, and the defaults, live in the config file.

### The config file

The config file is `%LOCALAPPDATA%\Fermi\config.toml`. It is created with the defaults on first run.
Restart the service after editing it. Settings you leave out keep their default values.

```toml
[model]
name = "qwen3.5:latest"          # any Ollama model with tool calling
keep_alive_seconds = 60          # how long the model stays in video memory; 0 = unload right after each request
think = "auto"                   # "off" | "on" | "auto"
num_ctx = 8192                   # context window (see below)

[think_auto]                     # "auto" turns thinking on for long or multi-step requests
max_words_without_thinking = 12
triggers = [" and ", " then ", " after ", " or ", "?", "maybe", "something", "every"]

[confirm]
auto_confirm = ["set_timer"]     # tools that run without pressing Enter

[web]
default_engine = "google"

[paths]
notes = "~/Documents/Fermi/notes.md"
todos = "~/Documents/Fermi/todos.json"

[folders]                        # extra names for open_folder
projects = "D:/Projects"

[apps]                           # extra names for open_app
browser = "Firefox"

[panel]
width = 580
monitor = "cursor"               # "cursor" | "primary"
```

See [default_config.toml](fermi/default_config.toml) for every setting.

**`num_ctx` matters.** Ollama reserves video memory for the whole context window when it loads a model. Recent
models default to very large windows (262k tokens for qwen3.5, about 16 GB), which spills onto the CPU and becomes
very slow. The service always sends `num_ctx`. 8192 is plenty for this use.

Files in `%LOCALAPPDATA%\Fermi`:

| File | What |
| --- | --- |
| `config.toml` | settings |
| `assistant.db` | timers, alarms and reminders |
| `logs\assistant.log` | service log (rotated, 5 × 1 MB), including per-request timings |
| `logs\plugin.log` | Flow Launcher plugin log |
| `service.json` | port and access token of the running service |
| `install.json` | how the plugin starts the service |

## Choosing a model

`evals\run_eval.py` runs a set of test requests ([evals/cases.jsonl](evals/cases.jsonl)) against each model with
thinking off, on and auto. In auto mode each request goes through the same rule the service uses (the
`[think_auto]` settings), and the run reports how many requests had thinking turned on. It checks both the tool chosen and the resolved arguments (for example that "tomorrow at 9"
became 09:00 the next day). It reports accuracy, median and 90th-percentile latency, cold-load time and video
memory use.

```powershell
.venv\Scripts\python evals\run_eval.py                                  # models from [eval] in your config.toml
.venv\Scripts\python evals\run_eval.py --models qwen3.5:4b --think off  # one model, thinking off
```

Results are saved to `evals\results\`.

### Results on the development machine

The test GPU (12 GB) uses about 1.3 GB of video memory for the desktop alone. The run used 49 cases,
`num_ctx = 8192`, and Ollama 0.40. Latency is per request with the model already loaded. Cold load is the time to
load the model into video memory, which adds to the first request after `keep_alive` expires. Video memory is the
peak increase measured with `nvidia-smi` during the run. Ollama's own figure is not used, because it reported only
1.2 GB for nemotron-3.5-bolt:e4b, which actually takes about 7.5 GB.

| Model | Thinking | Accuracy | Median | p90 | Cold load | Video memory |
| --- | --- | --- | --- | --- | --- | --- |
| qwen3.5:latest (9B) | off | 45/49 (92%) | 0.83 s | 1.13 s | 2.6 s | 6.5 GB |
| qwen3.5:latest (9B) | on | 48/49 (98%) | 1.38 s | 1.82 s | 2.6 s | 6.5 GB |
| qwen3.5:latest (9B) | auto | 47/49 (96%) | 0.84 s | 1.60 s | 2.6 s | 6.5 GB |
| qwen3.5:4b | off | 42/49 (86%) | 0.61 s | 0.79 s | 2.1 s | 4.0 GB |
| qwen3.5:4b | on | 45/49 (92%) | 1.05 s | 1.62 s | 2.1 s | 3.8 GB |
| qwen3.5:4b | auto | 41/49 (84%) | 0.58 s | 1.21 s | 2.1 s | 3.8 GB |
| mimo-v2.6:9b | off | 36/49 (73%) | 0.65 s | 0.74 s | 2.3 s | 6.4 GB |
| mimo-v2.6:9b | on | 39/49 (80%) | 0.83 s | 1.62 s | 2.3 s | 6.4 GB |
| mimo-v2.6:9b | auto | 36/49 (73%) | 0.71 s | 0.92 s | 2.3 s | 6.4 GB |
| nemotron-3.5-bolt:e4b | off | 47/49 (96%) | 0.36 s | 1.66 s | 3.9 s | 7.5 GB |
| nemotron-3.5-bolt:e4b | on | 47/49 (96%) | 0.68 s | 1.04 s | 3.9 s | 7.5 GB |
| nemotron-3.5-bolt:e4b | auto | 47/49 (96%) | 0.37 s | 0.77 s | 3.9 s | 7.5 GB |

Auto turned thinking on for 12 of the 49 requests for every model.

**Default: `qwen3.5:latest` with `think = "auto"`.** It is within one case of always-on thinking at about
thinking-off speed.

- **nemotron-3.5-bolt:e4b** is the fastest and as accurate in every mode, but it takes the most video memory
  (about 7.5 GB) and the longest to load.
- **qwen3.5:4b with thinking on** is the choice if video memory is tight (92% in under 4 GB). Without thinking,
  or with auto, it acts when it should ask a clarifying question ("set an alarm" → sets 6:30 AM).
- **mimo-v2.6:9b** often sends tool calls with no arguments and rarely asks clarifying questions.

Video memory is Ollama's own figure (`ollama ps`); the whole GPU's peak rose about 1 GB more during the runs.


## Adding a tool

Each tool is one file in [fermi/tools/](fermi/tools/) and is discovered automatically. A minimal
example:

```python
# fermi/tools/copy_to_clipboard.py
from ..win import clipboard
from .base import Tool, ToolContext


class CopyToClipboard(Tool):
    name = "copy_to_clipboard"
    description = "Copy text to the clipboard."           # what the model sees: keep it short
    parameters = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
    # requires_confirmation = True  (default; set False for read-only tools)

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return f"Copy to clipboard: “{args['text']}”"     # the line shown in the plan

    def execute(self, args: dict, ctx: ToolContext) -> str:
        clipboard.set_text(args["text"])
        return "Copied to clipboard"                     # shown in the notification


TOOL = CopyToClipboard()
```

The other hooks you can use:

- `normalize(args, ctx)` resolves and validates the arguments before the plan is shown, for example turning
  "in 10 minutes" into a timestamp. Raise `ToolError("…")` to show an error, or
  `ToolChoice(prompt, [(label, args), …])` to let the user pick between several matches.
- `countdown_seconds` sets a cancellable countdown after confirmation.
- `requires_confirmation = False` marks the tool as read-only.

To make a request skip the model entirely, add a rule to [fermi/fastpath.py](fermi/fastpath.py).
Add tests under `tests/` and a case or two to `evals/cases.jsonl`.

## How it works

```
Flow Launcher ──(JSON-RPC over stdio)──► plugin/main.py        (standard library only, no model calls)
                                              │  POST /ask, /preview  (127.0.0.1, per-start token)
                                              ▼
                     fermi service (pythonw, single instance, starts with Windows)
                       ├─ fast path: rule parser for common requests (no model)
                       ├─ Ollama /api/chat, streaming, with tools ──► plan ──► panel (PySide6)
                       ├─ tools ──► Windows (apps, audio, media keys, clipboard, power)
                       └─ scheduler (SQLite) ──► Windows notifications
```

- **Plugin.** It is deliberately thin. Flow Launcher starts it once and keeps it running. On Enter it grants the
  service permission to take the foreground (so the panel gets keyboard focus) and posts the query. If the service
  isn't running, the result offers to start it.
- **Every request** gets the current date, time and time zone in the system prompt.
- **Requests the fast path recognises** skip the model completely and go straight to the plan.
- **Local HTTP API.** It listens only on 127.0.0.1. It requires a random token written to `service.json` at
  startup, and rejects requests that come from a browser (an `Origin` header, or a `Host` other than
  localhost/127.0.0.1).

### Differences from the original brief

- `power(action)` is one tool with `lock | sleep | restart | shutdown`, instead of four.
- `cancel_scheduled(target)` takes an id, label, kind or time in one field.
- `open_folder(folder)` takes a known folder name, an alias or a path.
- The HTTP server is the standard library's, not FastAPI. It needs four endpoints and one fewer dependency
  starts faster.
- `open_app`, `open_url` and `web_search` require confirmation, because opening things counts as a change.
- `qwen3.5:9b` is installed as `qwen3.5:latest` on the development machine. Use whichever tag `ollama list`
  shows.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| "Fermi service isn't running" in Flow | Press Enter on it to start the service, or run `.venv\Scripts\pythonw -m fermi`. Check `logs\assistant.log` |
| No plugin results at all | Restart Flow Launcher. Check that Flow uses Python 3.14+ (Settings → General). Check `logs\plugin.log` |
| "Ollama isn't running" | Start Ollama, or check `ollama_url` |
| "model not found" | `ollama pull <name>`, or set `[model] name` to a model from `ollama list` |
| First request is slow | The model is loading into video memory (a few seconds; much longer the first time ever). Raise `keep_alive_seconds` to keep it loaded between requests |
| Requests are very slow and the CPU is busy | The model doesn't fit in video memory. Lower `num_ctx` or switch to a smaller model with `fermi model` (`ollama ps` shows the CPU/GPU split) |
| The panel doesn't take keyboard focus | Click it once. Windows sometimes refuses focus changes; the log notes when that happens |
| No notification sound | Windows Settings → System → Notifications → Fermi. Also check Focus / Do Not Disturb |
| "Port 47821 in use" | Another program uses the port: change `[server] port` |
| Wrong time for a reminder | The plan shows the resolved time before anything is set. Please report the phrase |

Useful commands:

```powershell
.venv\Scripts\python -m fermi status              # is the service running?
.venv\Scripts\python -m fermi ask "timer 5 min"   # send a request without Flow Launcher
.venv\Scripts\python -m fermi --console           # run in the foreground with logs in the terminal
```

## Development

```powershell
.venv\Scripts\python -m pytest
```

The tests use a fixed clock and temporary files. They don't need Ollama or touch your real timers or notes.

**Releases.** Pushing a tag `vX.Y.Z` that matches `Version` in `plugin/plugin.json` runs the tests and attaches
the plugin zip to a GitHub release ([.github/workflows/release.yml](.github/workflows/release.yml)).

**Plugin store.** For a Flow Launcher plugin store listing, set `Website` in `plugin.json` to the repository URL.
Note that the plugin zip alone is not enough: the service still has to be installed with `setup.ps1`.

## Uninstall

```powershell
.\scripts\uninstall.ps1
```

This stops the service and removes the startup entry, the plugin link and the notification registration. Options:

- `-RemoveData` also deletes config, scheduled items and logs.
- `-RemoveVenv` also deletes `.venv`.

Notes and to-dos in `Documents\Fermi` are never deleted automatically.

## License

MIT
