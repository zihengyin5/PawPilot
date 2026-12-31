# PawPilot

**Your computer, driven by a local AI. Nothing leaves your machine.**

PawPilot is an open-source desktop agent powered by local [Ollama](https://ollama.com)
vision models. It sees your screen, plans one step at a time, and controls mouse &
keyboard — with your confirmation before every risky action.

No cloud. No API keys. No telemetry. Your screen never leaves your PC.

![PawPilot demo — terminal confirmation flow next to the app it controls](docs/demo.svg)

> The image above is an annotated mock of a real run (terminal on the left, the
> controlled app on the right). To capture a real screenshot on Windows:
> run PawPilot, then `Win+Shift+S`. Screenshots PawPilot itself takes stay in
> RAM only, unless you pass `--save-screenshots DIR`.

## Why

Cloud computer-use agents upload screenshots of your entire desktop to someone
else's server. PawPilot runs the brain locally:

- **Local vision model** (Ollama, default `qwen2.5vl:7b`) understands your screen
- **One-step planner** — screenshot in, one validated JSON action out
- **Mouse & keyboard control** — click / double-click / right-click / move /
  type (incl. Chinese/Japanese via clipboard paste) / key / hotkey / scroll / wait
- **Safety gate** — click/type/key/hotkey need your OK first (configurable)
- **Emergency stop** — Ctrl+C, slam mouse to a screen corner, or a stop file
- **Privacy first** — screenshots stay in RAM, never uploaded, never saved by default

## Quick start

```bash
# 1. Install Ollama (https://ollama.com) and pull a vision model
ollama pull qwen2.5vl:7b

# 2. Install PawPilot
git clone https://github.com/zihengyin5/PawPilot
cd PawPilot
pip install -r requirements.txt        # or: pip install -e .

# 3. Verify Ollama + model are ready (no mouse/keyboard touched)
python -m pawpilot --check

# 4. Preview what it would do, without touching anything
python -m pawpilot --dry-run "open notepad and write hello"

# 5. Run for real — you confirm every risky action
python -m pawpilot "open notepad and write hello"
```

## GUI client

A clean PySide6 window: goal input, six one-click quick tasks, model
picker (populated from your Ollama), confirmation-mode and dry-run
options, start/stop, a live log, a compact GPU/VRAM/CPU readout (real
`nvidia-smi` + CPU numbers, `--` when unavailable), and a confirmation
dialog before every risky action — driving the exact same agent loop
as the CLI. Screenshots stay on your machine.

The glass theme uses Windows 11's native Acrylic/Mica support (Acrylic by
default), with an Acrylic fallback on Windows 10. If native effects are
unavailable, PawPilot paints the backdrop. Set `PAWPILOT_GLASS=painted`
to force that look or `PAWPILOT_GLASS=off` for a solid background.
The default is `auto`.

**Easiest (Windows): double-click `PawPilot.bat`** — it installs
dependencies on first run, then opens the GUI with no terminal. Inside,
six one-click quick-task buttons （记事本写字 / 计算器 / 浏览器搜索 /
文件管理 / 画图 / 系统设置） fill the goal and start immediately, or type
a goal in Chinese/English and press Enter / "开始".

```bash
pip install -r requirements-gui.txt
python -m pawpilot --gui        # or: pawpilot-gui / python pawpilot_gui.py
```

Notes:

- **Stop** takes effect at the next step boundary: a model call already in
  flight cannot be cancelled, but nothing executes after it returns, and a
  pending confirmation is released as "no".
- The window minimises itself when a run starts (toggleable), so it does
  not cover the app being controlled or confuse the model's screenshots.
  The confirmation dialog still pops up, on top, defaulting to "refuse".
- Closing the window mid-run asks first, then stops the agent.

### Packaging a Windows exe

```powershell
pip install -r requirements-gui.txt pyinstaller
python build_gui.py             # -> dist\PawPilot.exe
```

The window/taskbar/exe icon is Bubu (black background). The 256×256 PNG
is embedded in `pawpilot/icon.py`, so it works from a checkout, an
install, or the exe with no asset file to lose; `build_gui.py` derives
`app.ico` from it (generated if missing) and passes it as PyInstaller's
`--icon`.

`build_gui.py` runs PyInstaller `--onefile --windowed` on `pawpilot_gui.py`.
Build on Windows (PyInstaller does not cross-compile); the first build takes
a few minutes. The exe bundles Python + PySide6 + PawPilot, but **not**
Ollama or any model — the target machine still needs Ollama running with a
vision model pulled (`ollama pull qwen2.5vl:7b`). Unsigned exes will trigger
a Windows SmartScreen prompt on first launch ("More info" -> "Run anyway").

A run looks like this:

```text
$ python -m pawpilot "open notepad and write hello"
PawPilot 0.8.0 | model qwen2.5vl:7b | Ollama http://127.0.0.1:11434 (3 model(s) installed)
Starting in 3s — Ctrl+C to abort, slam mouse to a corner for emergency stop.
[1] launching notepad (forced, direct)
PawPilot wants to launch 'notepad' (direct, no Run dialog). Allow? [y/N] y
...
Done
```

## Safety

| Layer | How |
|---|---|
| Confirmation | Default `--confirm risky`: click/type/key/hotkey ask first. `--confirm always` asks for everything; `--yes` asks for nothing (not recommended). |
| Countdown | 3s before the first action (`--countdown 0` to skip). Ctrl+C aborts. |
| Emergency stop | Slam the mouse into any screen corner (pyautogui FAILSAFE), or Ctrl+C, or create the `--stop-file` from another terminal. |
| Action validation | Model output is schema-checked: unknown actions, out-of-range coordinates and oversized text are rejected, never executed. |
| Prompt-injection guard | The planner is instructed to treat on-screen text as data, not instructions. Confirmation is the real backstop — read before you press `y`. |

## Options

```text
python -m pawpilot [goal ...] [options]

  --model MODEL          Ollama vision model (default qwen2.5vl:7b, env PAWPILOT_MODEL)
  --ollama-url URL       Ollama base URL (default http://127.0.0.1:11434)
  --max-steps N          stop after N actions (default 50)
  --confirm MODE         always | risky (default) | never
  --yes                  shortcut for --confirm never
  --dry-run              plan and print actions, never touch mouse/keyboard
  --countdown SECONDS    abort window before starting (default 3)
  --stop-file PATH       stop before next action if this file appears
  --save-screenshots DIR also save step screenshots (off by default: privacy)
  --image-width N        screenshot width sent to model (default 1600)
  --no-grid              no labelled 0-1000 grid overlay on screenshots
  --no-verify            skip zoom-crop verification before clicks
  --repeat-limit N       max clicks per target before repeats are blocked (2)
  --check                verify Ollama + model, then exit
  --list-models          list installed Ollama models
```

Exit codes: `0` goal done / check OK, `1` setup error, `2` stopped early
(user refusal, emergency stop, max steps, unparseable model output).

## Models

Any Ollama **vision** model works. Coordinates are requested in 0–1000
normalized space and converted to real pixels at execution time, so
downscaling the screenshot for the model never skews clicks.

| Model | Notes |
|---|---|
| `qwen2.5vl:7b` | Default. Good grounding, fits in ~6 GB VRAM. |
| `qwen2.5vl:3b` | Faster / smaller GPUs, weaker grounding. |
| `llama3.2-vision:11b` | Alternative if you already have it. |

Smaller models miss small UI targets more often, so PawPilot stacks four
countermeasures (all on by default):

1. **Direct launch, forced in code** — opening a known app is one
   internal allowlisted launch step (`os.startfile`/`subprocess`),
   injected by the agent before the planner is consulted. No icon hunt,
   no Run dialog (its history pre-fill kept re-opening the Registry
   Editor instead of Settings), and the model cannot request launches.
2. **Grid overlay** — screenshots sent to the model carry a labelled
   0–1000 grid (major lines every 100, faint every 50), so coordinates are
   read off the image instead of guessed.
3. **Zoom verification** — before a click executes, the model re-checks it
   on a magnified crop with a crosshair at the exact landing spot and can
   correct the coordinates, or veto the click if the target isn't there.
4. **No repeat misses** — each action's outcome is measured (did the screen
   change?). A click that visibly did nothing, or a third click on the same
   target, is blocked and the planner must switch strategy.

Verification uses a native-resolution crop kept in memory. A proposed
correction requires a second, tighter check. Invalid replies, failed checks
and offsets outside the crop block the click. The live executor checks for
changes around the target after approval and replans if it moved. Clicks
therefore cost one or two extra model calls. `--no-verify` disables those
model calls. Quick tasks still use the selected confirmation policy.

## Architecture

```text
goal
  │
  ▼
┌────────────┐  screenshot (RAM only, downscaled)  ┌──────────────────┐
│  Planner   │ ◄────────────────────────────────── │  Screen capture  │
│ (Ollama    │                                     └──────────────────┘
│  vision)   │  one JSON action (0–1000 coords)
└─────┬──────┘
      ▼
┌────────────┐  validated schema   ┌────────────┐  confirm?   ┌────────────┐
│  Actions   │ ──────────────────► │ SafetyGate │ ──────────► │  Executor  │
└────────────┘                     └────────────┘             │ mouse/kbd  │
                                                              └────────────┘
```

```text
pawpilot/
  cli.py            argument parsing, startup checks, exit codes
  gui.py            PySide6 client: goal input, model picker, log, confirm dialog
  agent.py          the loop: capture → plan → confirm → execute
  planner.py        prompt + robust JSON step parsing
  actions.py        action schema, validation, 0–1000 → pixel conversion
  safety.py         confirmation modes, countdown, stop file, emergency stop
  executor.py       pyautogui executor + dry-run executor
  ollama_client.py  Ollama health/model check + chat (JSON mode)
  screen.py         screenshot capture (RAM only) + downscale
  config.py         defaults + PAWPILOT_MODEL / PAWPILOT_OLLAMA_URL env
tests/              Unit tests (Qt tests run offscreen, skipped without PySide6)
```

## Development

```bash
python -m unittest discover -s tests -v   # stdlib only, runs anywhere
```

The agent loop takes injected planner/capture/executor collaborators, so the
full loop — including user refusal, max-steps and planner-failure paths — is
tested without a real desktop.

## Status

**v0.4.0 — GUI client.** PySide6 window (goal input, model picker,
start/stop, live log, confirmation dialog) over the same agent loop, plus
a PyInstaller build script for a single-file Windows exe. Keyboard-first
app launch, grid overlay, zoom-crop click verification and repeat-miss
blocking underneath. Next: element detection for grounding,
multi-monitor support, app-specific skills.

Known limits: primary monitor only; needs a real desktop session
(Windows/macOS/X11 — not headless, Wayland capture may fail); model quality
decides click accuracy.

## License

MIT
