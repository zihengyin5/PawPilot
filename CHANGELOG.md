# Changelog

## 0.9.1 — 2027-01-01

- Fixed wrong-app launches: compound product names such as QQ音乐, 微信读书
  and 哔哩哔哩漫画 no longer open QQ, WeChat or Bilibili; they fall through
  to vision, which can click the real icon.
- More natural phrasings route deterministically: 在B站搜索X, 用谷歌搜X,
  YouTubeで猫を検索して, search YouTube for cats, 我想/能不能打开X,
  打开Windows设置. In-app searches (在微信里搜索…) still go to vision.
- Windows inbox programs (Notepad, Calculator, Explorer, PowerShell, …)
  launch by absolute %SystemRoot% path instead of a bare name that
  ShellExecute would search for in the current directory first.
  Duplicate launch candidates from overlapping install roots are tried once.

## 0.9.0 — 2026-12-31

- Rebuilt goal handling around deterministic launch and search intents in
  Chinese, English and Japanese. Only unresolved work reaches local vision.
- Added an allowlisted registry for 27 apps. Bilibili tries installed apps
  and Start Menu shortcuts before its website. Direct search URLs support
  Bilibili, YouTube, Google and GitHub.
- Added twelve one-click launches in the glass GUI, live language switching,
  saved preferences and CLI `--lang`. Quick launches use a background worker.
  Typed goals retain default confirmation. Dry runs preview launch plans.
- Added a fine grid to zoom crops and up to two verified click corrections.
  Missing targets, invalid responses and confidence below 0.5 trigger replanning.
- Restricted Ollama connections to loopback and disabled redirects and
  environment proxies. The model cannot request launches or Win+R.

## 0.8.0 — 2026-12-31

- Added a glass desktop theme with native Acrylic/Mica support on Windows 11,
  an Acrylic fallback on Windows 10 and a painted backdrop when native
  effects are unavailable. Set `PAWPILOT_GLASS` to `auto` (default), `native`
  (try native first), `painted` or `off` (solid background).
- Aligned the GPU, VRAM and CPU meters and rebalanced the task cards and
  log down to 760 × 590. The 布布 icon stays in the header and taskbar.

## 0.7.3 — 2026-12-31

- Fixed GUI flicker: the GPU/VRAM/CPU poller ran `nvidia-smi` every
  2s without CREATE_NO_WINDOW, so a black console window flashed on
  Windows (visible under pythonw). Stats labels are now fixed-width
  (no layout jitter as numbers change) and unchanged samples skip
  repaint entirely; changed values update in one batched pass.

## 0.7.2 — 2026-12-31

- Settings STILL opened the Registry Editor; root cause found: the Run
  dialog pre-fills its history (the last command, "regedit" from the
  earlier mishap), and between the GUI confirm dialogs the pasted
  "ms-settings:" could miss the Run box (modal focus steal), so Enter
  re-ran the stale history entry. App launch no longer uses win+r at
  all: one internal, allowlisted "launch" step executed directly via
  os.startfile (ShellExecute: URIs + App Paths) with subprocess
  fallback. The model cannot request "launch" (not in the action
  schema), and regedit is not launchable. One confirmation instead of
  three. The planner prompt now also tells the model to ctrl+a-clear
  the Run box if it ever opens an unknown app itself.

## 0.7.1 — 2026-12-31

- Bubu is now the software icon: window, taskbar, and packaged exe.
  The 256×256 black-background PNG is embedded in `pawpilot/icon.py`
  (base64, so no binary asset can go missing); the GUI sets it via
  `setWindowIcon`, and `build_gui.py` generates a multi-size
  `app.ico` from it for PyInstaller's `--icon` when needed.

## 0.7.0 — 2026-12-31

- Removed the logo/paw decoration: no paw badge, floating paw cursor,
  dock, gradient "desktop", traffic-light dots, typewriter animations,
  or emoji in the GUI/CLI output. The client is now a clean, professional
  light window — goal, quick tasks, model, options, start/stop, log,
  and a compact real GPU/VRAM/CPU readout. Behaviour is unchanged.

## 0.6.1 — 2026-12-31

- Fixed "打开设置" opening the Registry Editor instead of Settings.
  The mapping was already `ms-settings:`, but the `:` was typed with
  pyautogui.write, which assumes a US keyboard layout — on a
  Japanese/Chinese layout it can come out as another character, so the
  Run dialog never received the Settings URI. Text with punctuation
  (or non-ASCII) is now pasted via the clipboard, exactly as written;
  plain program names are still typed.
- Audited every app mapping: added the missing 浏览器/browser
  (→ msedge, which ships with Windows; explicit chrome/firefox still
  win), 文件管理器/文件管理， 系统设置， 控制面板/control panel,
  命令提示符. There is deliberately no regedit mapping. ASCII keywords
  now need word boundaries ("open password manager" no longer launches
  Word). New tests/test_app_launch.py covers every mapping, every GUI
  quick task, and the paste-exactly behaviour.

## 0.6.0 — 2026-12-31

- Easier to use: six one-click quick-task buttons （记事本写字 / 计算器 /
  浏览器搜索 / 文件管理 / 画图 / 系统设置） — clicking one fills the goal
  and starts immediately; bigger "▶ 一键开始" button and goal box;
  Chinese-first examples in the placeholder rotation.
- `PawPilot.bat`: double-click launcher for Windows — finds Python,
  installs dependencies on first run only, then opens the GUI with no
  console window. Put a shortcut/copy on the desktop and never type
  `python -m pawpilot --gui` again.
- 64 tests (3 new: quick-task definitions, launcher script, offscreen
  Qt quick-button fill-and-start wiring).

## 0.5.0 — 2026-12-31

- GUI redesigned after the demo video: deep navy-purple gradient
  "desktop", left dock with a pulsing mint paw logo and shortcuts
  (goal / run / stop / models / log), central rounded window card,
  and a click-through mint paw cursor floating over the card with a
  sparkle trail (faster while a run is in flight).
- Top-right GPU / VRAM / CPU overlay with animated bars, fed by real
  numbers (`nvidia-smi` + OS CPU counters, polled off-thread every
  2s); unavailable sources show `--`, never invented values.
- "Thinking locally..." status pill with animated dots while running;
  the goal placeholder types itself through examples and the latest
  log line types into an activity line, like the demo.
- Confirmation dialog restyled to match (still defaults to refuse).
  All behaviour is unchanged: same agent loop, safety gate, stop
  semantics and minimise-on-start.
- 61 tests (4 new: nvidia-smi/CPU/overlay formatting, typing cycle,
  offscreen Qt dock/overlay/thinking-pill wiring).

## 0.4.0 — 2026-12-31

- PySide6 GUI client (`pawpilot/gui.py`): goal input, model picker fed from
  Ollama's installed-model list, confirmation-mode / dry-run / max-steps
  options, start/stop buttons, live log, and a confirmation dialog
  (default: refuse) before risky actions. The agent runs in a worker
  thread; its print/confirm hooks are bridged to the UI, so the loop,
  safety gate and forced app launch are exactly the CLI's.
- Stop button: the agent gained a `stop_check` hook polled before each
  step and before execution; stopping also releases a pending
  confirmation as "no". A model call in flight cannot be cancelled, but
  nothing executes after it returns.
- Launch it with `python -m pawpilot --gui`, `pawpilot-gui`, or
  `python pawpilot_gui.py` (needs `requirements-gui.txt`; the CLI keeps
  working without PySide6).
- Packaging: `build_gui.py` builds a single-file windowed
  `dist/PawPilot.exe` via PyInstaller. Ollama + model are not bundled.
- 57 tests (14 new: GUI helpers, confirm gate, stop hook, offscreen Qt
  window/dialog wiring, build command).

## 0.3.1 — 2026-12-30

- Forced app-launch sequence: when the goal opens a known app, the agent
  itself executes win+r -> type program name -> enter as the first three
  steps, before the planner is consulted. Previously this was only a
  prompt hint; in a real run qwen2.5vl:7b pressed win+r, then clicked an
  icon instead of typing "notepad" and opened the Registry Editor.
  Confirmation gates still apply to each forced step. After the launch,
  the planner is told not to click the app icon or relaunch it.
- Regression tests: planner is never called for the first three steps;
  refusal mid-sequence stops before execution.

## 0.3.0 — 2026-12-30

Click-accuracy release, after a real run where qwen2.5vl:7b kept clicking
the wrong spot for the Notepad icon.

- Keyboard-first app launch: goals naming a known app get a deterministic
  mandatory hint (hotkey win+r, type program name, enter) — no icon hunting.
  Key aliases normalized (windows/super/meta -> win, return -> enter, ...).
- Grid overlay: screenshots sent to the model carry a labelled 0-1000 grid
  (major lines/labels every 100, faint lines every 50); the prompt teaches
  cell interpolation. `--no-grid` to disable.
- Zoom verification: before a click executes, a second model call checks a
  magnified crop with a crosshair at the landing spot and can correct the
  coordinates or veto the click. `--no-verify` to disable.
- Repeat-miss blocking: action outcomes are measured via screen
  fingerprints ("NO visible change"); a repeat of an ineffective click, or
  a third click on the same target (`--repeat-limit`), is blocked and the
  planner must switch strategy. Three blocks in a row stops as "stuck".
- Click actions carry a `target` name, shown in confirmation prompts.
- Default screenshot width 1280 -> 1600 (`--image-width`).
- 40 headless unit tests (14 new grounding tests).

## 0.2.0 — 2026-12-30

Runnable MVP.

- Agent loop with injected collaborators (fully testable headless):
  capture → plan → confirm → execute, with max-steps, user-refusal,
  emergency-stop and planner-failure handling.
- Action schema with validation; coordinates in 0–1000 normalized space,
  converted to pixels at execution time.
- Safety: confirmation modes (`always`/`risky`/`never`), start countdown,
  pyautogui corner FAILSAFE, optional stop file, Ctrl+C.
- Ollama client: health + model check with friendly errors, JSON mode,
  `--check` / `--list-models`.
- CLI: `--dry-run`, `--yes`, `--model`, `--ollama-url`, `--max-steps`,
  `--countdown`, `--stop-file`, `--save-screenshots`, exit codes.
- Typing non-ASCII text (Chinese/Japanese) via clipboard paste.
- Screenshots stay in RAM; downscaled for the model; saving is opt-in.
- 26 headless unit tests; README with demo diagram and safety table.

## 0.1.0 — 2026-12-30

Initial skeleton: planner prompt, safety gate stub, Ollama client,
pyautogui executor.

## Next
- Multi-language support (user request 2026-12-31)
