"""Allowlisted app launches, mouse and keyboard execution.

pyautogui is imported lazily so the package (and its tests) import fine on
headless machines. DryRunExecutor records actions without touching the OS —
use it to preview exactly what the agent would do.
"""
from __future__ import annotations

import os
import sys
import time
import webbrowser

from .actions import LAUNCH_PROGRAMS, Action
from .apps import APPS, PROGRAMS, resolve_launch
from .i18n import t
from .safety import EmergencyStop


def _open(candidate):
    if candidate.kind == "web":
        return webbrowser.open(candidate.target)
    return os.startfile(candidate.target) is not False


def launch_app(key, query=None, *, dry_run=False, lang="en", opener=None,
               platform=None, environ=None, exists=os.path.isfile, listdir=os.listdir,
               check_stop=None):
    """Only registry keys cross this boundary. The opener sees resolved targets."""
    if key not in APPS:
        raise ValueError(t("forbidden", lang))
    plan = resolve_launch(key, query, platform=platform or sys.platform,
                          environ=os.environ if environ is None else environ,
                          exists=exists, listdir=listdir)
    attempted = []
    for candidate in plan:
        # Overlapping install roots can resolve to the same target twice;
        # retrying an identical failure only delays the working fallback.
        if candidate.target in attempted:
            continue
        if check_stop:
            check_stop()
        attempted.append(candidate.target)
        if dry_run:
            continue
        try:
            if (opener or _open)(candidate) is not False:
                return candidate.target
        except (OSError, webbrowser.Error):
            continue
    app = APPS[key].label(lang)
    if dry_run:
        return t("preview", lang, detail=" → ".join(attempted) or app)
    raise RuntimeError(t("launch_failed", lang, app=app, targets=", ".join(attempted) or "—"))


class LaunchExecutor:
    """A launch needs neither display dimensions nor a mouse backend."""
    def __init__(self, lang="en", check_stop=None):
        self.lang = lang
        self.check_stop = check_stop

    def execute(self, action, *, dry_run=False):
        if action.type != "launch" or action.text not in LAUNCH_PROGRAMS:
            raise ValueError(t("forbidden", self.lang))
        return launch_app(PROGRAMS[action.text].key, action.extra.get("query"),
                          lang=self.lang, check_stop=self.check_stop, dry_run=dry_run)


class DryRunExecutor:
    def __init__(self, screen_w: int = 1920, screen_h: int = 1080, print_fn=print, lang="en"):
        self.lang = lang
        self.screen_w, self.screen_h = screen_w, screen_h
        self.print_fn = print_fn
        self.executed: list[Action] = []

    def execute(self, action: Action) -> str | None:
        self.executed.append(action)
        if action.type == "launch":
            plan = LaunchExecutor(self.lang).execute(action, dry_run=True)
            self.print_fn(plan)
            return plan
        detail = action.localized(self.lang)
        if action.x is not None and action.y is not None:
            px, py = action.to_pixels(self.screen_w, self.screen_h)
            detail += f" → ({px}, {py}) px"
        self.print_fn(t("preview", self.lang, detail=detail))


class PyAutoGuiExecutor:
    check_live_target = True

    def __init__(self, screen_w: int, screen_h: int, lang="en"):
        self.lang = lang
        try:
            import pyautogui
        except ImportError as e:  # pragma: no cover
            raise RuntimeError(
                "pyautogui — pip install -r requirements.txt"
            ) from e
        pyautogui.FAILSAFE = True  # slam mouse to a corner to abort
        pyautogui.PAUSE = 0.1
        self.gui = pyautogui
        self.screen_w, self.screen_h = screen_w, screen_h

    def _point(self, action: Action) -> tuple[int, int]:
        # HiDPI screenshots can contain more pixels than mouse coordinates.
        return action.to_pixels(*self.gui.size())

    def _type_text(self, text: str) -> None:
        # Paste punctuation and non-ASCII text to avoid keyboard layout errors.
        if text.isascii() and all(c.isalnum() or c in " ._-" for c in text):
            self.gui.write(text, interval=0.02)
            return
        # Paste via clipboard, restoring nothing (clipboard is replaced).
        try:
            import pyperclip
        except ImportError as e:
            raise RuntimeError(
                "pyperclip — pip install pyperclip"
            ) from e
        pyperclip.copy(text)
        self.gui.hotkey("ctrl", "v")

    def execute(self, action: Action) -> str | None:
        if action.type == "launch":
            return LaunchExecutor().execute(action)
        gui = self.gui
        try:
            kind = action.type
            if kind in ("click", "double_click", "right_click", "move"):
                x, y = self._point(action)
                gui.moveTo(x, y, duration=0.25)
                if kind == "click":
                    gui.click(x, y)
                elif kind == "double_click":
                    gui.doubleClick(x, y)
                elif kind == "right_click":
                    gui.rightClick(x, y)
            elif kind == "type":
                self._type_text(action.text)
            elif kind == "key":
                gui.press(action.text)
            elif kind == "hotkey":
                gui.hotkey(*action.text.split("+"))
            elif kind == "scroll":
                if action.x is not None and action.y is not None:
                    x, y = self._point(action)
                    gui.moveTo(x, y, duration=0.2)
                gui.scroll(action.amount)
            elif kind == "wait":
                time.sleep(action.seconds)
            else:  # pragma: no cover - parse_action already rejects these
                raise ValueError(f"unknown action {kind}")
        except gui.FailSafeException as e:
            raise EmergencyStop(t("corner", self.lang)) from e


def make_executor(dry_run: bool, screen_w: int, screen_h: int, print_fn=print, lang="en"):
    if dry_run:
        return DryRunExecutor(screen_w, screen_h, print_fn, lang)
    return PyAutoGuiExecutor(screen_w, screen_h, lang)


def execute(action: Action, screen_w: int = 1920, screen_h: int = 1080) -> str | None:
    """Backwards-compatible one-shot helper."""
    if action.type == "launch":
        return LaunchExecutor().execute(action)
    PyAutoGuiExecutor(screen_w, screen_h).execute(action)
