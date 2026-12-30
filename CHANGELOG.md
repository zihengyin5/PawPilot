# Changelog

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
