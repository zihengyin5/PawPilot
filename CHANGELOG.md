# Changelog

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
