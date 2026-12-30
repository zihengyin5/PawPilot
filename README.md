# 🐾 PawPilot

**Your computer, driven by a local AI. Nothing leaves your machine.**

PawPilot is an open-source desktop agent powered by local [Ollama](https://ollama.com) models. It sees your screen, plans tasks, and controls mouse & keyboard — with your confirmation before every risky action.

No cloud. No API keys. No telemetry. Your screen never leaves your PC.

## Why

Cloud computer-use agents upload screenshots of your entire desktop to someone else's server. PawPilot runs the brain locally:

- 🧠 **Local vision model** (Ollama) understands your screen
- 📋 **Task planner** breaks goals into steps
- 🖱️ **Mouse & keyboard control** executes them
- 🛡️ **Safety gate** — every click/type/delete needs your OK first (configurable)
- 🔒 **Privacy first** — screenshots stay in RAM, never uploaded

## Quick start

```bash
# 1. Install Ollama + a vision model
ollama pull qwen2.5vl:7b

# 2. Install PawPilot
pip install -r requirements.txt

# 3. Run
python -m pawpilot "open notepad and write hello"
```

## Architecture

```
goal → Planner (local LLM) → steps → SafetyGate (confirm) → Executor (mouse/keyboard)
              ↑                                                    |
              └──────── Screenshot + vision model ◄────────────────┘
```

## Status

Early skeleton. Core loop, safety gate and Ollama client are in; grounding accuracy and app-specific skills are next.

## License

MIT
