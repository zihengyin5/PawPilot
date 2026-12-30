"""The agent loop: screenshot -> plan -> verify -> confirm -> execute -> repeat.

All collaborators are injectable so the loop is fully testable headless
with a fake planner/capture/executor (see tests/test_agent.py).

Anti-miss machinery (small models click the wrong icon, then click it
again): proposed clicks are verified on a zoomed crop and corrected;
repeat clicks on the same target are blocked and the planner is told to
switch strategy (keyboard first); each action's outcome is measured by
comparing screen fingerprints and fed back into the history.

App launches are forced in code, not prompted: when the goal opens a
known app, the first step is a direct internal "launch"
(``planner.launch_sequence``, subprocess/os.startfile — no Run dialog,
whose history pre-fill kept re-opening the Registry Editor) and the
planner is not consulted until it has run. Confirmation still applies.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field, replace

from .actions import POINT_TYPES
from .config import Config
from .planner import PlannerError, launch_sequence
from .safety import EmergencyStop, check_stop_file, confirm, countdown
from .screen import change_ratio, fingerprint

MAX_CONSECUTIVE_PLAN_FAILURES = 3
MAX_CONSECUTIVE_BLOCKS = 3  # blocked clicks in a row before giving up "stuck"
NO_CHANGE_THRESHOLD = 0.01  # <1% of thumbnail pixels changed = no effect
CLICK_TYPES = ("click", "double_click", "right_click")


@dataclass
class AgentResult:
    # done | stopped_by_user | emergency_stop | max_steps | planner_failed | stuck
    status: str
    steps_taken: int = 0
    history: list[dict] = field(default_factory=list)
    message: str = ""


class Agent:
    def __init__(self, config: Config, planner, capture_fn, executor_factory,
                 confirm_fn=confirm, print_fn=print, sleep_fn=time.sleep,
                 stop_check=None):
        self.config = config
        self.planner = planner
        self.capture_fn = capture_fn
        self.executor_factory = executor_factory  # (screen_w, screen_h) -> executor
        self.confirm_fn = confirm_fn
        self.print = print_fn
        self.sleep = sleep_fn
        # Optional () -> bool polled before each step / execution; the GUI
        # stop button uses it (CLI uses Ctrl+C / stop file instead).
        self.stop_check = stop_check

    def _maybe_save(self, screenshot, step_no: int) -> None:
        directory = self.config.save_screenshots
        if not directory:
            return
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, f"step-{step_no:03d}.png")
        screenshot.image.save(path)
        self.print(f"📸 saved {path} (you asked for --save-screenshots)")

    def _repeat_reason(self, action, history: list[dict]) -> str | None:
        """Why this click is a doomed repeat, or None if it may proceed."""
        if action.type not in CLICK_TYPES:
            return None
        target = (action.target or "").strip().lower()
        same_target = [h for h in history
                       if h.get("type") in CLICK_TYPES and target
                       and str(h.get("target", "")).strip().lower() == target]
        if len(same_target) >= self.config.max_repeat_clicks:
            return (f"{action.target!r} was already clicked "
                    f"{len(same_target)} times without finishing the goal")
        # One identical click that visibly did nothing is enough to block.
        for h in history:
            if (h.get("type") in CLICK_TYPES
                    and "no visible change" in str(h.get("outcome", "")).lower()
                    and h.get("x") is not None
                    and abs(h["x"] - action.x) <= 50
                    and abs(h["y"] - action.y) <= 50):
                return ("a click at nearly the same spot already had "
                        "NO visible change — it missed")
        return None

    def _verify(self, goal: str, action, shot):
        """Zoom-crop verification. Returns (action, block_reason|None)."""
        if not (self.config.verify_clicks and action.type in CLICK_TYPES
                and hasattr(self.planner, "verify_click")):
            return action, None
        try:
            ver = self.planner.verify_click(goal, action, shot)
        except Exception as e:  # verifier unavailable: proceed unverified
            self.print(f"⚠️  Click verification unavailable ({e}); proceeding.")
            return action, None
        if ver.on_target:
            self.print(f"🎯 Verified on target ({action.x}, {action.y})")
            return action, None
        if ver.dx or ver.dy:
            fixed = replace(action,
                            x=max(0, min(1000, action.x + ver.dx)),
                            y=max(0, min(1000, action.y + ver.dy)))
            self.print(f"🎯 Click corrected ({action.x}, {action.y}) -> "
                       f"({fixed.x}, {fixed.y}): {ver.reason}")
            return fixed, None
        return action, (f"zoom verification says the crosshair is not on "
                        f"{action.target or 'the target'} ({ver.reason})")

    def run(self, goal: str) -> AgentResult:
        cfg = self.config
        history: list[dict] = []
        failures = 0
        blocks = 0
        executor = None
        prev_fingerprint = None
        pending: dict | None = None  # last executed entry awaiting its outcome
        forced = launch_sequence(goal)  # direct launch, no model, no Run dialog
        try:
            countdown(cfg.countdown, sleep_fn=self.sleep, print_fn=self.print)
            for step_no in range(1, cfg.max_steps + 1):
                if self.stop_check is not None and self.stop_check():
                    raise EmergencyStop("Stopped by user (stop button)")
                check_stop_file(cfg.stop_file)
                shot = self.capture_fn(cfg.max_image_width)
                self._maybe_save(shot, step_no)
                # Measure the previous action's effect on the screen.
                fp = fingerprint(shot.image)
                if pending is not None:
                    ratio = change_ratio(prev_fingerprint, fp)
                    if ratio is None:
                        pending["outcome"] = "unknown"
                    elif ratio < NO_CHANGE_THRESHOLD:
                        pending["outcome"] = "NO visible change"
                    else:
                        pending["outcome"] = f"screen changed ({ratio:.0%})"
                    pending = None
                prev_fingerprint = fp
                if executor is None:
                    executor = self.executor_factory(shot.screen_w, shot.screen_h)
                if forced:
                    step = forced.pop(0)
                    failures = 0
                else:
                    try:
                        step = self.planner.next_step(goal, history, shot)
                    except PlannerError as e:
                        failures += 1
                        self.print(f"⚠️  Could not parse model step ({failures}/"
                                   f"{MAX_CONSECUTIVE_PLAN_FAILURES}): {e}")
                        if failures >= MAX_CONSECUTIVE_PLAN_FAILURES:
                            return AgentResult("planner_failed", len(history),
                                               history, str(e))
                        history.append({"action": "(unparseable model output)",
                                        "reason": str(e)[:200]})
                        continue
                    failures = 0
                if step.reason:
                    self.print(f"[{step_no}] {step.reason}")
                if step.done:
                    self.print("Done")
                    return AgentResult("done", len(history), history, step.reason)
                action = step.action
                if action.type in POINT_TYPES and step.target:
                    action.target = step.target
                action, block = self._verify(goal, action, shot)
                if block is None:
                    block = self._repeat_reason(action, history)
                if block is not None:
                    blocks += 1
                    self.print(f"🚫 Blocked {action.describe()}: {block}. "
                               "Switching strategy (keyboard first).")
                    history.append({
                        "action": f"(blocked {action.describe()})",
                        "type": "blocked", "target": action.target,
                        "reason": f"{block}. Do NOT click this again — use a "
                                  "keyboard shortcut (win+r to open apps, "
                                  "alt+tab, ctrl+l) or a different UI path.",
                        "outcome": "not executed",
                    })
                    if blocks >= MAX_CONSECUTIVE_BLOCKS:
                        return AgentResult(
                            "stuck", len(history), history,
                            "Planner kept proposing clicks that were blocked; "
                            "stopping instead of clicking the wrong thing.")
                    continue
                blocks = 0
                if not self.confirm_fn(action, cfg.confirm_mode):
                    self.print("⛔ Stopped by user (action not allowed)")
                    return AgentResult("stopped_by_user", len(history), history,
                                       action.describe())
                if self.stop_check is not None and self.stop_check():
                    raise EmergencyStop("Stopped by user (stop button)")
                check_stop_file(cfg.stop_file)
                executor.execute(action)
                entry = {"action": action.describe(), "type": action.type,
                         "x": action.x, "y": action.y, "target": action.target,
                         "reason": step.reason, "outcome": "pending"}
                history.append(entry)
                pending = entry
                self.sleep(0.5)  # let the UI settle before the next screenshot
            self.print(f"⏹️  Reached max steps ({cfg.max_steps}) without finishing")
            return AgentResult("max_steps", len(history), history)
        except EmergencyStop as e:
            self.print(f"🛑 {e}")
            return AgentResult("emergency_stop", len(history), history, str(e))
        except KeyboardInterrupt:
            self.print("🛑 Interrupted (Ctrl+C)")
            return AgentResult("emergency_stop", len(history), history, "Ctrl+C")
