"""Safety gate + emergency stop.

Layers, cheapest first:
1. Every risky action needs explicit human confirmation (default mode).
2. A countdown before the first action gives you time to Ctrl+C.
3. pyautogui FAILSAFE: slam the mouse into a screen corner to abort.
4. Optional stop file: create it from another terminal and the agent stops
   before its next action.
5. Ctrl+C at any time.
"""
from __future__ import annotations

import os
import time

from .actions import Action, RISKY_TYPES as RISKY
from .i18n import t


class EmergencyStop(RuntimeError):
    """Raised when the user aborts (failsafe corner, Ctrl+C, stop file)."""


def needs_confirmation(action: Action, mode: str) -> bool:
    if mode == "never":
        return False
    if mode == "always":
        return True
    return action.is_risky  # "risky" (default)


def confirm(action: Action, mode: str = "risky", input_fn=input, lang="en") -> bool:
    if not needs_confirmation(action, mode):
        return True
    try:
        ans = input_fn(t("question", lang, action=action.confirmation_text(lang)) + " [y/N] ")
    except (EOFError, KeyboardInterrupt):
        return False
    return ans.strip().lower() in ("y", "yes")


def countdown(seconds: float, sleep_fn=time.sleep, print_fn=print, lang="en") -> None:
    if seconds <= 0:
        return
    print_fn(t("countdown", lang, n=seconds))
    try:
        sleep_fn(seconds)
    except KeyboardInterrupt as e:
        raise EmergencyStop(t("emergency_stop", lang)) from e


def check_stop_file(path: str | None, lang="en") -> None:
    if path and os.path.exists(path):
        raise EmergencyStop(f"{t('stop_file', lang)} {path!r}")
