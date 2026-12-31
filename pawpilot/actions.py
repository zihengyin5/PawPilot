"""Action schema: what the model may ask for, validated before anything runs.

Coordinates from the model are normalized to 0..1000 on both axes (the
convention vision models are most reliable with). They are converted to real
pixels only at execution time, using the actual screen size, so a downscaled
screenshot sent to the model never skews clicks.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

ACTION_TYPES = {
    "click", "double_click", "right_click", "move",
    "type", "key", "hotkey", "scroll", "wait",
}
# Actions that change state on the user's machine and need confirmation
# in the default "risky" mode.
RISKY_TYPES = {"click", "double_click", "right_click", "type", "key", "hotkey",
               "launch"}
# "launch" is INTERNAL ONLY: built by planner.launch_sequence for known
# apps, executed via subprocess/os.startfile. It is deliberately absent
# from ACTION_TYPES, so model output can never request launching an
# arbitrary program. Only these programs may be launched (planner's
# APP_LAUNCH values must stay a subset; a test enforces it).
LAUNCH_PROGRAMS = {
    "notepad", "calc", "mspaint", "explorer", "cmd", "powershell",
    "chrome", "msedge", "firefox", "code", "winword", "excel",
    "powerpnt", "ms-settings:", "control", "taskmgr",
}
POINT_TYPES = {"click", "double_click", "right_click", "move"}
MAX_TEXT_LEN = 2000
MAX_WAIT_SECONDS = 30.0
# Key names models commonly emit -> pyautogui names. "win" is what makes
# the keyboard-first app launch (win+r) work.
KEY_ALIASES = {
    "windows": "win", "super": "win", "meta": "win", "winleft": "win",
    "cmd": "command", "command": "command",
    "return": "enter", "escape": "esc", "del": "delete",
    "control": "ctrl", "option": "alt",
}


class ActionError(ValueError):
    """The model produced an action we refuse to execute."""


@dataclass
class Action:
    type: str
    x: int | None = None  # normalized 0..1000
    y: int | None = None
    text: str = ""
    amount: int = 0  # scroll ticks (positive = up)
    seconds: float = 1.0  # wait duration
    target: str = ""  # what a point action aims at, e.g. "notepad icon"
    extra: dict = field(default_factory=dict)

    @property
    def is_risky(self) -> bool:
        return self.type in RISKY_TYPES

    def to_pixels(self, screen_w: int, screen_h: int) -> tuple[int, int]:
        if self.x is None or self.y is None:
            raise ActionError(f"{self.type} has no coordinates")
        px = round(self.x / 1000 * (screen_w - 1))
        py = round(self.y / 1000 * (screen_h - 1))
        return max(0, min(screen_w - 1, px)), max(0, min(screen_h - 1, py))

    def describe(self) -> str:
        if self.type in POINT_TYPES:
            if self.target:
                return f"{self.type} {self.target!r} at ({self.x}, {self.y}) [0-1000 scale]"
            return f"{self.type} at ({self.x}, {self.y}) [0-1000 scale]"
        if self.type == "launch":
            return f"launch {self.text!r} (direct, no Run dialog)"
        if self.type == "type":
            shown = self.text if len(self.text) <= 80 else self.text[:77] + "..."
            return f"type {shown!r}"
        if self.type in ("key", "hotkey"):
            return f"{self.type} {self.text!r}"
        if self.type == "scroll":
            return f"scroll {self.amount:+d} ticks"
        if self.type == "wait":
            return f"wait {self.seconds:g}s"
        return self.type

    def confirmation_text(self) -> str:
        # Logs are abbreviated, approval must cover the complete payload.
        return f"type {self.text!r}" if self.type == "type" else self.describe()

    def to_dict(self) -> dict:
        d: dict = {"type": self.type}
        if self.x is not None:
            d["x"] = self.x
        if self.y is not None:
            d["y"] = self.y
        if self.text:
            d["text"] = self.text
        if self.target:
            d["target"] = self.target
        if self.type == "scroll":
            d["amount"] = self.amount
        if self.type == "wait":
            d["seconds"] = self.seconds
        return d


def _finite_number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _coord(value, name: str) -> int:
    if not _finite_number(value):
        raise ActionError(f"{name} must be a number 0..1000, got {value!r}")
    ivalue = int(round(value))
    if not 0 <= ivalue <= 1000:
        raise ActionError(f"{name}={ivalue} out of range 0..1000")
    return ivalue


def parse_action(raw) -> Action:
    """Validate a raw dict from the model. Raises ActionError on anything odd."""
    if not isinstance(raw, dict):
        raise ActionError(f"action must be an object, got {type(raw).__name__}")
    atype = str(raw.get("type", "")).strip().lower()
    if atype not in ACTION_TYPES:
        raise ActionError(f"unknown action type {atype!r}; allowed: {sorted(ACTION_TYPES)}")

    action = Action(type=atype)
    target = raw.get("target", "")
    if isinstance(target, str):
        action.target = target.strip()[:120]
    if atype in POINT_TYPES:
        if "x" not in raw or "y" not in raw:
            raise ActionError(f"{atype} needs x and y (0..1000)")
        action.x = _coord(raw["x"], "x")
        action.y = _coord(raw["y"], "y")
    elif atype == "type":
        text = raw.get("text", "")
        if not isinstance(text, str) or not text:
            raise ActionError("type needs non-empty text")
        if len(text) > MAX_TEXT_LEN:
            raise ActionError(f"type text too long ({len(text)} > {MAX_TEXT_LEN})")
        action.text = text
    elif atype in ("key", "hotkey"):
        text = str(raw.get("text", "")).strip().lower()
        if not text:
            raise ActionError(f"{atype} needs text, e.g. 'enter' or 'ctrl+c'")
        parts = [KEY_ALIASES.get(p.strip(), p.strip())
                 for p in text.replace("+", " ").split() if p.strip()]
        if not parts:
            raise ActionError("missing key")
        if atype == "key" and len(parts) != 1:
            raise ActionError("key takes a single key; use hotkey for combos")
        action.text = "+".join(parts)
    elif atype == "scroll":
        amount = raw.get("amount", raw.get("y", -5))
        if not _finite_number(amount):
            raise ActionError("scroll amount must be a number")
        action.amount = max(-50, min(50, int(amount)))
        if action.amount == 0:
            raise ActionError("scroll amount must not be 0")
        if "x" in raw and "y" in raw:  # optional scroll position
            action.x = _coord(raw["x"], "x")
            action.y = _coord(raw["y"], "y")
    elif atype == "wait":
        seconds = raw.get("seconds", 1)
        if not _finite_number(seconds):
            raise ActionError("wait seconds must be a number")
        action.seconds = max(0.1, min(MAX_WAIT_SECONDS, seconds))
    return action
