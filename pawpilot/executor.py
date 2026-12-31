"""Mouse & keyboard execution.

pyautogui is imported lazily so the package (and its tests) import fine on
headless machines. DryRunExecutor records actions without touching the OS —
use it to preview exactly what the agent would do.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

from .actions import LAUNCH_PROGRAMS, Action
from .safety import EmergencyStop


class DryRunExecutor:
    def __init__(self, screen_w: int = 1920, screen_h: int = 1080, print_fn=print):
        self.screen_w, self.screen_h = screen_w, screen_h
        self.print_fn = print_fn
        self.executed: list[Action] = []

    def execute(self, action: Action) -> None:
        self.executed.append(action)
        detail = action.describe()
        if action.x is not None and action.y is not None:
            px, py = action.to_pixels(self.screen_w, self.screen_h)
            detail += f" -> pixel ({px}, {py})"
        self.print_fn(f"🧪 [dry-run] would {detail}")


class PyAutoGuiExecutor:
    check_live_target = True

    def __init__(self, screen_w: int, screen_h: int):
        try:
            import pyautogui
        except ImportError as e:  # pragma: no cover
            raise RuntimeError(
                "pyautogui is required: pip install -r requirements.txt"
            ) from e
        pyautogui.FAILSAFE = True  # slam mouse to a corner to abort
        pyautogui.PAUSE = 0.1
        self.gui = pyautogui
        self.screen_w, self.screen_h = screen_w, screen_h

    def _point(self, action: Action) -> tuple[int, int]:
        # HiDPI screenshots can contain more pixels than mouse coordinates.
        return action.to_pixels(*self.gui.size())

    def _type_text(self, text: str) -> None:
        # pyautogui.write assumes a US keyboard layout. Plain letters/digits
        # are layout-safe, but punctuation is not: on a Japanese/Chinese
        # layout the ":" in "ms-settings:" (Shift+; on US) can come out as a
        # different character, so the Run dialog never sees the Settings URI.
        # Anything beyond [A-Za-z0-9 ._-] — and all non-ASCII text, which
        # pyautogui cannot type at all — goes through the clipboard instead.
        if text.isascii() and all(c.isalnum() or c in " ._-" for c in text):
            self.gui.write(text, interval=0.02)
            return
        # Paste via clipboard, restoring nothing (clipboard is replaced).
        try:
            import pyperclip
        except ImportError as e:
            raise RuntimeError(
                "Typing this text needs pyperclip: pip install pyperclip"
            ) from e
        pyperclip.copy(text)
        self.gui.hotkey("ctrl", "v")

    def _launch(self, program: str) -> None:
        """Launch a known app directly — never via the Run dialog.

        Why: the win+r sequence kept opening the Registry Editor instead
        of Settings. The Run box pre-fills its history (last command,
        e.g. "regedit" from an earlier mishap); between the GUI confirm
        dialogs the paste of "ms-settings:" could miss the Run box
        (focus stolen by the modal), and the following Enter then
        re-ran the stale history entry. Direct launch has no history,
        no focus, no keyboard layout: os.startfile (ShellExecute)
        resolves URIs (ms-settings:) and App Paths names (chrome,
        code, winword); subprocess is the fallback.
        """
        if program not in LAUNCH_PROGRAMS:
            raise ValueError(f"launch not allowed: {program!r}")
        if sys.platform == "win32" and hasattr(os, "startfile"):
            try:
                os.startfile(program)  # noqa: S606 - allowlisted above
                return
            except OSError:
                pass  # fall through to subprocess
        subprocess.Popen([program])  # noqa: S603 - allowlisted above

    def execute(self, action: Action) -> None:
        if action.type == "launch":
            self._launch(action.text)
            return
        gui = self.gui
        try:
            t = action.type
            if t in ("click", "double_click", "right_click", "move"):
                x, y = self._point(action)
                gui.moveTo(x, y, duration=0.25)
                if t == "click":
                    gui.click(x, y)
                elif t == "double_click":
                    gui.doubleClick(x, y)
                elif t == "right_click":
                    gui.rightClick(x, y)
            elif t == "type":
                self._type_text(action.text)
            elif t == "key":
                gui.press(action.text)
            elif t == "hotkey":
                gui.hotkey(*action.text.split("+"))
            elif t == "scroll":
                if action.x is not None and action.y is not None:
                    x, y = self._point(action)
                    gui.moveTo(x, y, duration=0.2)
                gui.scroll(action.amount)
            elif t == "wait":
                time.sleep(action.seconds)
            else:  # pragma: no cover - parse_action already rejects these
                raise ValueError(f"unknown action {t}")
        except gui.FailSafeException as e:
            raise EmergencyStop(
                "Emergency stop: mouse slammed to a screen corner"
            ) from e


def make_executor(dry_run: bool, screen_w: int, screen_h: int):
    if dry_run:
        return DryRunExecutor(screen_w, screen_h)
    return PyAutoGuiExecutor(screen_w, screen_h)


def execute(action: Action, screen_w: int = 1920, screen_h: int = 1080) -> None:
    """Backwards-compatible one-shot helper."""
    PyAutoGuiExecutor(screen_w, screen_h).execute(action)
