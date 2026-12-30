"""The agent loop: screenshot -> plan -> confirm -> execute -> repeat.

All collaborators are injectable so the loop is fully testable headless
with a fake planner/capture/executor (see tests/test_agent.py).
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from .config import Config
from .planner import PlannerError
from .safety import EmergencyStop, check_stop_file, confirm, countdown

MAX_CONSECUTIVE_PLAN_FAILURES = 3


@dataclass
class AgentResult:
    status: str  # done | stopped_by_user | emergency_stop | max_steps | planner_failed
    steps_taken: int = 0
    history: list[dict] = field(default_factory=list)
    message: str = ""


class Agent:
    def __init__(self, config: Config, planner, capture_fn, executor_factory,
                 confirm_fn=confirm, print_fn=print, sleep_fn=time.sleep):
        self.config = config
        self.planner = planner
        self.capture_fn = capture_fn
        self.executor_factory = executor_factory  # (screen_w, screen_h) -> executor
        self.confirm_fn = confirm_fn
        self.print = print_fn
        self.sleep = sleep_fn

    def _maybe_save(self, screenshot, step_no: int) -> None:
        directory = self.config.save_screenshots
        if not directory:
            return
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, f"step-{step_no:03d}.png")
        screenshot.image.save(path)
        self.print(f"📸 saved {path} (you asked for --save-screenshots)")

    def run(self, goal: str) -> AgentResult:
        cfg = self.config
        history: list[dict] = []
        failures = 0
        executor = None
        try:
            countdown(cfg.countdown, sleep_fn=self.sleep, print_fn=self.print)
            for step_no in range(1, cfg.max_steps + 1):
                check_stop_file(cfg.stop_file)
                shot = self.capture_fn(cfg.max_image_width)
                self._maybe_save(shot, step_no)
                if executor is None:
                    executor = self.executor_factory(shot.screen_w, shot.screen_h)
                try:
                    step = self.planner.next_step(goal, history, shot)
                except PlannerError as e:
                    failures += 1
                    self.print(f"⚠️  Could not parse model step ({failures}/"
                               f"{MAX_CONSECUTIVE_PLAN_FAILURES}): {e}")
                    if failures >= MAX_CONSECUTIVE_PLAN_FAILURES:
                        return AgentResult("planner_failed", len(history), history, str(e))
                    history.append({"action": "(unparseable model output)",
                                    "reason": str(e)[:200]})
                    continue
                failures = 0
                if step.reason:
                    self.print(f"🐾 [{step_no}] {step.reason}")
                if step.done:
                    self.print("✅ Done")
                    return AgentResult("done", len(history), history, step.reason)
                action = step.action
                if not self.confirm_fn(action, cfg.confirm_mode):
                    self.print("⛔ Stopped by user (action not allowed)")
                    return AgentResult("stopped_by_user", len(history), history,
                                       action.describe())
                check_stop_file(cfg.stop_file)
                executor.execute(action)
                history.append({"action": action.describe(), "reason": step.reason})
                self.sleep(0.5)  # let the UI settle before the next screenshot
            self.print(f"⏹️  Reached max steps ({cfg.max_steps}) without finishing")
            return AgentResult("max_steps", len(history), history)
        except EmergencyStop as e:
            self.print(f"🛑 {e}")
            return AgentResult("emergency_stop", len(history), history, str(e))
        except KeyboardInterrupt:
            self.print("🛑 Interrupted (Ctrl+C)")
            return AgentResult("emergency_stop", len(history), history, "Ctrl+C")
