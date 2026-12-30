"""Command-line entry point: `python -m pawpilot "goal"` / `pawpilot "goal"`."""
from __future__ import annotations

import argparse
import sys

from . import __version__
from .agent import Agent
from .config import CONFIRM_MODES, Config
from .executor import make_executor
from .ollama_client import OllamaClient, OllamaError
from .planner import Planner
from .screen import capture

EXIT_OK, EXIT_ERROR, EXIT_STOPPED = 0, 1, 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pawpilot",
        description="PawPilot — a local AI agent that drives your computer. "
                    "Screenshots never leave your machine.",
    )
    p.add_argument("goal", nargs="*", help='what to do, e.g. "open notepad and write hello"')
    p.add_argument("--model", default=None,
                   help="Ollama vision model (default: qwen2.5vl:7b, env PAWPILOT_MODEL)")
    p.add_argument("--ollama-url", default=None,
                   help="Ollama base URL (default http://127.0.0.1:11434)")
    p.add_argument("--max-steps", type=int, default=50)
    p.add_argument("--confirm", choices=CONFIRM_MODES, default="risky",
                   help="always = confirm every action; risky = click/type/key only "
                        "(default); never = no confirmation")
    p.add_argument("--yes", action="store_true",
                   help="shortcut for --confirm never (you are on your own)")
    p.add_argument("--dry-run", action="store_true",
                   help="plan and print actions, but never touch mouse/keyboard")
    p.add_argument("--countdown", type=float, default=3.0,
                   help="seconds before the first action (Ctrl+C to abort)")
    p.add_argument("--stop-file", default=None,
                   help="if this file appears, stop before the next action")
    p.add_argument("--save-screenshots", default=None, metavar="DIR",
                   help="also save step screenshots to DIR (off by default: privacy)")
    p.add_argument("--timeout", type=float, default=300.0,
                   help="seconds to wait for one model reply")
    p.add_argument("--image-width", type=int, default=1600,
                   help="screenshot width sent to the model (default 1600; "
                        "larger = easier icon grounding, slower)")
    p.add_argument("--no-grid", action="store_true",
                   help="do not draw the labelled 0-1000 grid on screenshots")
    p.add_argument("--no-verify", action="store_true",
                   help="skip the zoom-crop verification pass before clicks "
                        "(faster, less accurate)")
    p.add_argument("--repeat-limit", type=int, default=2,
                   help="max clicks on the same target before PawPilot blocks "
                        "repeats and forces a strategy switch (default 2)")
    p.add_argument("--gui", action="store_true",
                   help="open the PySide6 GUI client (needs requirements-gui.txt)")
    p.add_argument("--check", action="store_true",
                   help="only verify Ollama + model, then exit")
    p.add_argument("--list-models", action="store_true",
                   help="list models installed in Ollama, then exit")
    p.add_argument("--version", action="version", version=f"PawPilot {__version__}")
    return p


def config_from_args(args) -> Config:
    cfg = Config.from_env()
    if args.model:
        cfg.model = args.model
    if args.ollama_url:
        cfg.ollama_url = args.ollama_url
    cfg.max_steps = args.max_steps
    cfg.confirm_mode = "never" if args.yes else args.confirm
    cfg.dry_run = args.dry_run
    cfg.countdown = args.countdown
    cfg.stop_file = args.stop_file
    cfg.save_screenshots = args.save_screenshots
    cfg.timeout = args.timeout
    cfg.max_image_width = args.image_width
    cfg.grid = not args.no_grid
    cfg.verify_clicks = not args.no_verify
    cfg.max_repeat_clicks = args.repeat_limit
    return cfg.validate()


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.gui:
        from .gui import main as gui_main
        return gui_main()
    try:
        cfg = config_from_args(args)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return EXIT_ERROR

    client = OllamaClient(cfg.ollama_url, timeout=cfg.timeout)
    try:
        if args.list_models:
            models = client.list_models()
            print("\n".join(models) if models else "(no models installed)")
            return EXIT_OK
        installed = client.check(cfg.model)
    except OllamaError as e:
        print(f"Error: {e}", file=sys.stderr)
        return EXIT_ERROR

    print(f"PawPilot {__version__} | model {cfg.model} | Ollama {cfg.ollama_url} "
          f"({len(installed)} model(s) installed)")
    if args.check:
        print("Ollama is running and the model is ready.")
        return EXIT_OK

    goal = " ".join(args.goal).strip() or input("Goal: ").strip()
    if not goal:
        print("No goal given.", file=sys.stderr)
        return EXIT_ERROR
    if cfg.dry_run:
        print("🧪 Dry-run: actions will be printed, not executed.")
    elif cfg.confirm_mode == "never":
        print("⚠️  --yes: actions run WITHOUT confirmation. "
              "Slam mouse to a corner or Ctrl+C to stop.")

    agent = Agent(
        cfg,
        planner=Planner(client, cfg.model, grid=cfg.grid),
        capture_fn=capture,
        executor_factory=lambda w, h: make_executor(cfg.dry_run, w, h),
    )
    try:
        result = agent.run(goal)
    except RuntimeError as e:  # e.g. screen capture unavailable
        print(f"Error: {e}", file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK if result.status == "done" else EXIT_STOPPED


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
