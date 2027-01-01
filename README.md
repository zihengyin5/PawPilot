# PawPilot 0.9.1

**Launch an app in one click. Use local vision for tasks that need the screen.**

PawPilot recognizes Chinese, English and Japanese goals before it takes a
screenshot or connects to Ollama. Opening a known app or searching a supported
site works without an installed model. Typed goals ask for approval by default.

## Quick start

On Windows, double-click `PawPilot.bat` to install the dependencies on first
use and start the GUI. From a checkout with Python 3.10 or later you can also run

```bash
pip install -r requirements-gui.txt
python -m pawpilot --gui
```

For CLI use, install with `pip install -r requirements.txt` or `pip install -e .`.

```bash
python -m pawpilot --dry-run "open Bilibili"
python -m pawpilot --lang zh "打开哔哩哔哩并搜索小猫"
python -m pawpilot --lang ja "YouTubeを開いて、ジャズを検索"
python -m pawpilot "open GitHub and search for C++"
python -m pawpilot "open settings"
```

For desktop tasks beyond direct launches and searches, install
[Ollama](https://ollama.com) and pull a local vision model.

```bash
ollama pull qwen2.5vl:7b
python -m pawpilot --check
python -m pawpilot "open notepad and type hello"
```

## One-click tasks and languages

The glass window has twelve quick launch buttons in a compact grid. Choose
**Bilibili, YouTube, GitHub, X, ChatGPT, WeChat, Steam, VS Code, Notepad,
Calculator, Files or Settings**. The click authorizes that single launch.
A worker opens the app immediately and logs the accepted destination or
failure. Your draft goal stays intact. No countdown, additional confirmation,
screenshot or model call is involved. **Dry run** previews the plan instead.

Use the language selector in Run options to switch the interface live. PawPilot
saves your selection in `PawPilot/language.json` under the user configuration
directory (`%APPDATA%`, `$XDG_CONFIG_HOME` or `~/.config`). The first run and CLI
use `PAWPILOT_LANG`, the environment or the system locale, falling back to
English. Use `--lang zh`, `--lang en` or `--lang ja` for a single invocation.
All three goal languages work in any interface language.

## How routing works

| Input | What runs |
|---|---|
| Quick launch button | A fixed registry key goes straight to the launch executor. |
| `打开B站` or `launch Bilibili` | The agent asks for approval and tries the registered launch plan. |
| `open Google and search for 猫 & dogs` | The default browser opens one encoded search URL, skipping the desktop app. |
| `open notepad and type hello` | PawPilot launches Notepad first. The planner receives only `type hello` and a history entry saying Notepad is already open. |
| `Click the Save button` | The local vision loop inspects the screen and verifies the target before approval. |

On Windows, each app can specify a protocol URI, known executable paths and
names, exact Start Menu shortcut names and a web fallback, in that order.
PawPilot checks Program Files, Program Files (x86), local and roaming app data,
then searches the user and common Start Menu Programs folders recursively.
The first accepted destination is logged. The OS accepting a launch does not
guarantee the window has loaded. If all candidates fail, PawPilot reports the
failure and stops. Other platforms use registered web destinations where available.

**Bilibili** tries installed executables such as `bilibili.exe` and
`哔哩哔哩.exe` and matching `.lnk` shortcuts before opening
<https://www.bilibili.com>. A search goes directly to
`https://search.bilibili.com/all?keyword={q}` with the query URL-encoded.
Neither path clicks an icon or opens the Windows Run dialog.

| Supported apps | Names |
|---|---|
| Direct web search and launch | Bilibili, YouTube, Google, GitHub |
| Communication and entertainment | X (Twitter), ChatGPT, WeChat (Weixin), QQ, Steam, Discord, Spotify |
| Developer tools and browsers | VS Code, Chrome, Edge, Firefox |
| Windows tools | Notepad, Calculator, Paint, File Explorer, Settings, Task Manager, Command Prompt, PowerShell, Control Panel |
| Office | Word, Excel, PowerPoint |

## GUI client

For typed tasks, enter a goal and press Enter or Start. Refresh lists the
installed Ollama models on demand. The header shows GPU, VRAM and CPU readings
when available and `--` otherwise.

The glass theme uses Windows 11's native Acrylic/Mica support (Acrylic by
default), with an Acrylic fallback on Windows 10. If native effects are
unavailable, PawPilot paints the backdrop. Set `PAWPILOT_GLASS=painted`
to force that look or `PAWPILOT_GLASS=off` for a solid background.
The default is `auto`.

- **Stop** takes effect at the next step boundary. A model call already in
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
install, or the exe with no asset file to lose. `build_gui.py` derives
`app.ico` from it (generated if missing) and passes it as PyInstaller's
`--icon`.

`build_gui.py` runs PyInstaller `--onefile --windowed` on `pawpilot_gui.py`.
Build on Windows (PyInstaller does not cross-compile). The first build takes
a few minutes. The exe bundles Python, PySide6 and PawPilot. Ollama and
the vision model are separate installs, needed only for the vision path.
Unsigned exes may trigger a Windows SmartScreen prompt.

## Safety

| Layer | How |
|---|---|
| Confirmation | Typed goals default to `--confirm risky` for launches, searches, clicks, typing and keys. The GUI defaults to refusal. `--confirm always` covers every action. `--yes` disables questions. |
| Countdown | 3s before a live agent run (`--countdown 0` to skip). Ctrl+C aborts. |
| Emergency stop | Use Stop, Ctrl+C or the configured `--stop-file`. During mouse and keyboard control, move the pointer to a screen corner for the pyautogui failsafe. |
| Action validation | Model output is schema-checked. Unknown actions, out-of-range coordinates and oversized text are rejected, never executed. |
| Prompt-injection guard | The planner is instructed to ignore instructions in on-screen text. Confirmation is the real backstop — read before you press `y`. |

Only the internal router and quick buttons can initiate registered launches.
The executor rejects unknown tokens. The model action schema excludes
`launch` and rejects Win+R. Settings uses `ms-settings:`. Registry Editor
(`regedit`) is excluded. Review all proposed input before approval, especially
in terminals.

PawPilot sends screenshots only to a loopback Ollama endpoint with redirects
and environment proxies disabled. Use a local model. Screenshots stay in
memory unless you select `--save-screenshots`. Opening a website or searching
sends the requested URL and query to your browser and the selected site.

## Options

```text
python -m pawpilot [goal ...] [options]

  --lang LANG            zh | en | ja
  --gui                  open the PySide6 client
  --model MODEL          Ollama vision model (default qwen2.5vl:7b, env PAWPILOT_MODEL)
  --ollama-url URL       loopback URL (default http://127.0.0.1:11434)
  --max-steps N          stop after N actions (default 50)
  --confirm MODE         always | risky (default) | never
  --yes                  shortcut for --confirm never
  --dry-run              preview actions without launching, clicking or typing
  --countdown SECONDS    abort window before starting (default 3)
  --stop-file PATH       stop before next action if this file appears
  --save-screenshots DIR also save step screenshots (off by default: privacy)
  --timeout SECONDS      time allowed per model response (default 300)
  --image-width N        screenshot width sent to model (default 1600)
  --no-grid              no labelled 0-1000 grid overlay on screenshots
  --no-verify            skip zoom-crop verification before clicks
  --repeat-limit N       max clicks per target before repeats are blocked (2)
  --check                verify Ollama + model, then exit
  --list-models          list installed Ollama models
```

The CLI returns `0` on success, `1` for setup or execution errors and `2` for an early stop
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

The planner prefers keyboard shortcuts. For clicks it reads a labelled
0–1000 grid, checks the exact label to distinguish similar elements and aims
for the center. Verification uses a magnified native-resolution crop with a
fine grid and crosshair. It can correct the point twice. Each correction gets
a new crop and must pass verification before the user is asked to approve.

A missing target, confidence below 0.5, malformed reply or excessive offset
blocks the click and triggers replanning. After approval PawPilot checks for
local changes before clicking. It blocks repeated misses and stops after
three consecutive blocked attempts. `--no-verify` bypasses model verification.

## Architecture

```text
CLI or typed GUI goal → intents.py → agent.py
                                     ├─ launch or search → approval → executor.py → apps.py
                                     └─ remaining work → local Ollama check → vision loop
Quick button → quick_tasks.py → GUI worker → executor.py → apps.py

Vision loop
screen.py → planner.py → actions.py → crop verification → safety.py → executor.py
    ↑                                                                     │
    └─────────────────────── outcome and replan ──────────────────────────┘
```

`apps.py` defines the app registry and resolves candidates with injectable
platform, environment and filesystem functions. `executor.py` performs the
OS calls. `i18n.py` holds interface translations and language preferences.
The CLI and GUI use the same agent and safety rules for typed goals.

## Development

```bash
python3 -m unittest discover -s tests
python3 -m compileall -q pawpilot tests build_gui.py pawpilot_gui.py
```

Tests use fake launchers, planners and screenshots. Qt tests use the
offscreen platform and skip when PySide6 is unavailable. Live vision control
requires a desktop session and uses the primary monitor. Capture can fail
under Wayland. Model accuracy varies.

## License

MIT
