"""Command-line entry point for deterministic goals and local desktop control."""
from __future__ import annotations

import argparse
import sys
from functools import partial

from . import __version__
from .agent import Agent
from .config import CONFIRM_MODES, Config
from .i18n import LANGUAGES, detect_language, t
from .ollama_client import OllamaClient
from .screen import capture

EXIT_OK, EXIT_ERROR, EXIT_STOPPED = 0, 1, 2


def build_parser(lang=None) -> argparse.ArgumentParser:
    lang = lang or detect_language()

    def label(key):
        return t(key, lang)

    p = argparse.ArgumentParser(prog="pawpilot", description=label("description"),
                                add_help=False)
    p._positionals.title = label("goal")
    p._optionals.title = label("options")
    p.add_argument("-h", "--help", action="help", help=label("help"))
    p.add_argument("goal", nargs="*", metavar=label("goal"), help=label("example"))
    p.add_argument("--lang", choices=LANGUAGES, default=lang, help=label("language"))
    p.add_argument("--model", help=label("model") + " (PAWPILOT_MODEL)")
    p.add_argument("--ollama-url", help=label("url") + " (http://127.0.0.1:11434)")
    p.add_argument("--max-steps", type=int, default=50, help=label("steps"))
    p.add_argument("--confirm", choices=CONFIRM_MODES, default="risky", help=label("confirm_help"))
    p.add_argument("--yes", action="store_true", help=label("yes_help"))
    p.add_argument("--dry-run", action="store_true", help=label("dry_notice"))
    p.add_argument("--countdown", type=float, default=3.0, help=label("countdown_help"))
    p.add_argument("--stop-file", help=label("stop_help"))
    p.add_argument("--save-screenshots", metavar="DIR", help=label("save_help"))
    p.add_argument("--timeout", type=float, default=300.0, help=label("timeout"))
    p.add_argument("--image-width", type=int, default=1600, help=label("width"))
    p.add_argument("--no-grid", action="store_true", help=label("grid"))
    p.add_argument("--no-verify", action="store_true", help=label("verify"))
    p.add_argument("--repeat-limit", type=int, default=2, help=label("repeat"))
    p.add_argument("--gui", action="store_true", help=label("gui"))
    p.add_argument("--check", action="store_true", help=label("check"))
    p.add_argument("--list-models", action="store_true", help=label("list"))
    p.add_argument("--version", action="version", version=f"PawPilot {__version__}",
                   help=label("version"))
    return p


def config_from_args(args) -> Config:
    cfg = Config.from_env()
    cfg.lang = args.lang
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
    # Select language before argparse renders even --help.
    pre = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    pre.add_argument("--lang")
    selected, _ = pre.parse_known_args(argv)
    args = build_parser(selected.lang).parse_args(argv)
    lang = args.lang
    if args.gui:
        from .gui import main as gui_main
        return gui_main(lang=selected.lang, dry_run=args.dry_run)
    try:
        cfg = config_from_args(args)
        if args.list_models or args.check:
            client = OllamaClient(cfg.ollama_url, timeout=cfg.timeout, lang=lang)
            if args.list_models:
                print("\n".join(client.list_models()) or t("no_models", lang))
            else:
                client.check(cfg.model)
                print(t("checked", lang))
            return EXIT_OK
        goal = " ".join(args.goal).strip() or input(t("goal_prompt", lang)).strip()
        if not goal:
            print(t("empty_goal", lang), file=sys.stderr)
            return EXIT_ERROR
        if cfg.dry_run:
            print(t("dry_notice", lang))
        elif cfg.confirm_mode == "never":
            print(t("unsafe", lang))
        result = Agent(cfg, planner=None, capture_fn=partial(capture, lang=cfg.lang)).run(goal)
    except (ValueError, RuntimeError, OSError, EOFError) as e:
        print(f"{t('error', lang)} — {e}", file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK if result.status == "done" else EXIT_STOPPED


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
