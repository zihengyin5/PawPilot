"""Route before touching the desktop. Vision only sees unresolved work."""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field, replace
from functools import partial

from .actions import POINT_TYPES
from .config import Config
from .executor import DryRunExecutor, LaunchExecutor, PyAutoGuiExecutor
from .i18n import t
from .intents import banned_launch, parse_intent
from .ollama_client import OllamaClient
from .planner import Planner, PlannerError
from .safety import EmergencyStop, check_stop_file, confirm, countdown
from .screen import change_ratio, fingerprint, local_fingerprint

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
    def __init__(self, config: Config, planner, capture_fn, executor_factory=None,
                 confirm_fn=None, print_fn=print, sleep_fn=time.sleep,
                 stop_check=None):
        self.config = config
        self.planner = planner
        self.capture_fn = capture_fn
        self.executor_factory = executor_factory  # (screen_w, screen_h) -> executor
        self.confirm_fn = confirm_fn or partial(confirm, lang=config.lang)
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
        self.print(f"{t('saved', self.config.lang)} {path}")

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
        for h in reversed(history):
            if str(h.get("outcome", "")).startswith("screen changed"):
                break
            if (h.get("type") in CLICK_TYPES
                    and "no visible change" in str(h.get("outcome", "")).lower()
                    and h.get("x") is not None
                    and abs(h["x"] - action.x) <= 12
                    and abs(h["y"] - action.y) <= 12):
                return ("a click at nearly the same spot already had "
                        "NO visible change — it missed")
        return None

    def _verify(self, goal: str, action, shot):
        """Every corrected point needs its own positive, confident verdict."""
        if not self.config.verify_clicks or action.type not in CLICK_TYPES:
            return action, None
        if not callable(getattr(self.planner, "verify_click", None)):
            return action, "verification unavailable"
        origin = action
        visited = set()
        for attempt in range(3):
            self._check_stop()
            visited.add((action.x, action.y))
            try:
                ver = self.planner.verify_click(goal, action, shot)
            except EmergencyStop:
                raise
            except Exception as e:
                return action, f"verification unavailable ({e})"
            self._check_stop()
            if not ver or getattr(ver, "visible", True) is not True or re.search(
                    r"not (?:visible|in (?:the )?crop|found)|invisible|看不到|不可见|見えない",
                    getattr(ver, "reason", ""), re.I):
                return action, "target not visible"
            confidence = getattr(ver, "confidence", None)
            if type(confidence) not in (int, float) or not .5 <= confidence <= 1:
                return action, "low confidence"
            if (type(ver.on_target) is not bool or type(ver.dx) is not int
                    or type(ver.dy) is not int):
                return action, "invalid verification"
            if ver.on_target and not (ver.dx or ver.dy):
                self.print(f"{t('verified', self.config.lang)} ({action.x}, {action.y})")
                return action, None
            if ver.on_target or attempt == 2 or not (ver.dx or ver.dy):
                return action, "no verified center"
            fixed = replace(action, x=action.x + ver.dx, y=action.y + ver.dy)
            if ((fixed.x, fixed.y) in visited
                    or not (0 <= fixed.x <= 1000 and 0 <= fixed.y <= 1000)
                    or max(abs(ver.dx), abs(ver.dy), abs(fixed.x - origin.x),
                           abs(fixed.y - origin.y)) > 140):
                return action, "unsafe correction"
            self.print(f"{t('corrected', self.config.lang)} ({action.x}, {action.y})"
                       f" → ({fixed.x}, {fixed.y})")
            action = fixed

    def _target_changed(self, shot, action, before):
        fresh = self.capture_fn(self.config.max_image_width)
        self._check_stop()
        after = local_fingerprint(fresh, action.x, action.y)
        ratio = change_ratio(before, after)
        return fresh.size != shot.size or ratio is None or ratio > .04

    def _check_stop(self):
        if self.stop_check is not None and self.stop_check():
            raise EmergencyStop(t("stop_requested", self.config.lang))
        check_stop_file(self.config.stop_file, self.config.lang)

    def _executor(self, width=0, height=0):
        if self.config.dry_run:
            return DryRunExecutor(width, height, self.print, self.config.lang)
        if self.executor_factory:
            return self.executor_factory(width, height)
        if not width:
            return LaunchExecutor(self.config.lang, self._check_stop)
        return PyAutoGuiExecutor(width, height, self.config.lang)

    def _launch(self, intent, history):
        cfg = self.config
        action = intent.action()
        if not cfg.dry_run and not self.confirm_fn(action, cfg.confirm_mode):
            self.print(t("stopped_by_user", cfg.lang))
            return AgentResult("stopped_by_user", message=action.localized(cfg.lang))
        self._check_stop()
        target = self._executor().execute(action)
        if not cfg.dry_run:
            self.print(t("opened", cfg.lang, app=intent.app.label(cfg.lang), target=target))
        reason = (f"Preview of opening {intent.app.en}" if cfg.dry_run
                  else f"{intent.app.en} is already open")
        history.append({"action": action.describe(), "type": "launch", "reason": reason,
                        "outcome": "preview" if cfg.dry_run else "launched"})
        if not intent.remainder:
            return AgentResult("done", 1, history, target or "")
        if not cfg.dry_run:
            self.sleep(0.5)
        return None

    def run(self, goal: str) -> AgentResult:
        cfg = self.config
        history: list[dict] = []
        failures = 0
        blocks = 0
        executor = None
        prev_fingerprint = local = dimensions = None
        pending: dict | None = None  # last executed entry awaiting its outcome
        lang = cfg.lang
        intent = parse_intent(goal)
        if banned_launch(goal) or (intent and banned_launch(intent.remainder)):
            self.print(t("forbidden", lang))
            return AgentResult("stopped_by_user", message=t("forbidden", lang))
        try:
            if not cfg.dry_run:
                countdown(cfg.countdown, sleep_fn=self.sleep, print_fn=self.print, lang=lang)
            if intent:
                self._check_stop()
                result = self._launch(intent, history)
                if result:
                    return result
                goal = intent.remainder
            for step_no in range(len(history) + 1, cfg.max_steps + 1):
                self._check_stop()
                if self.planner is None:
                    client = OllamaClient(cfg.ollama_url, timeout=cfg.timeout, lang=lang)
                    installed = client.check(cfg.model)
                    self.print(f"{cfg.model} | {cfg.ollama_url} | "
                               + t("models", lang, n=len(installed)))
                    self.planner = Planner(client, cfg.model, grid=cfg.grid)
                    self._check_stop()
                shot = self.capture_fn(cfg.max_image_width)
                self._maybe_save(shot, step_no)
                # Measure the previous action's effect on the screen.
                fp = fingerprint(shot.image)
                if pending is not None:
                    ratio = change_ratio(prev_fingerprint, fp)
                    local_change = 0
                    if local is not None:
                        current = local_fingerprint(shot, pending["x"], pending["y"])
                        local_change = change_ratio(local, current) or 0
                        local = None
                    if local_change >= .025:
                        pending["outcome"] = "screen changed near target"
                    elif ratio is None:
                        pending["outcome"] = "unknown"
                    elif ratio < NO_CHANGE_THRESHOLD:
                        pending["outcome"] = "NO visible change"
                    else:
                        pending["outcome"] = f"screen changed ({ratio:.0%})"
                    pending = None
                prev_fingerprint = fp
                try:
                    step = self.planner.next_step(goal, history, shot)
                    if not step.done and step.action.type == "launch":
                        raise PlannerError(t("forbidden", lang))
                except PlannerError as e:
                    failures += 1
                    self.print(f"{t('planner_failed', lang)} "
                               f"({failures}/{MAX_CONSECUTIVE_PLAN_FAILURES}) — {e}")
                    if failures >= MAX_CONSECUTIVE_PLAN_FAILURES:
                        return AgentResult("planner_failed", len(history), history, str(e))
                    history.append({"action": "(unparseable model output)",
                                    "reason": str(e)[:200]})
                    continue
                failures = 0
                if step.reason:
                    self.print(f"[{step_no}] {step.reason}")
                if step.done:
                    self.print(t("done", lang))
                    return AgentResult("done", len(history), history, step.reason)
                action = step.action
                if action.type in POINT_TYPES and step.target:
                    action.target = step.target
                self._check_stop()
                action, block = self._verify(goal, action, shot)
                self._check_stop()
                if block is None:
                    block = self._repeat_reason(action, history)
                if block is None:
                    if not cfg.dry_run and not self.confirm_fn(action, cfg.confirm_mode):
                        self.print(t("stopped_by_user", lang))
                        return AgentResult("stopped_by_user", len(history), history,
                                           action.localized(lang))
                    self._check_stop()
                    if dimensions != shot.size:
                        dimensions = shot.size
                        executor = self._executor(shot.screen_w, shot.screen_h)
                    if action.type in CLICK_TYPES:
                        local = local_fingerprint(shot, action.x, action.y)
                        if (getattr(executor, "check_live_target", False)
                                and self._target_changed(shot, action, local)):
                            block = "Target changed during approval. Re-plan from a fresh screenshot"
                if block is not None:
                    local = None
                    blocks += 1
                    self.print(f"{t('blocked', lang)} {action.localized(lang)}")
                    history.append({
                        "action": f"(blocked {action.describe()})",
                        "type": "blocked", "target": action.target,
                        "reason": f"{block}. Do NOT click this again — use a "
                                  "keyboard shortcut or a different UI path.",
                        "outcome": "not executed",
                    })
                    if blocks >= MAX_CONSECUTIVE_BLOCKS:
                        return AgentResult(
                            "stuck", len(history), history,
                            t("stuck", lang))
                    continue
                blocks = 0
                self._check_stop()
                executor.execute(action)
                entry = {"action": action.describe(), "type": action.type,
                         "x": action.x, "y": action.y, "target": action.target,
                         "reason": step.reason, "outcome": "pending"}
                history.append(entry)
                pending = entry
                self.sleep(0.5)  # let the UI settle before the next screenshot
            self.print(f"{t('max_steps', lang)} ({cfg.max_steps})")
            return AgentResult("max_steps", len(history), history)
        except EmergencyStop as e:
            self.print(f"🛑 {e}")
            return AgentResult("emergency_stop", len(history), history, str(e))
        except KeyboardInterrupt:
            self.print(f"{t('emergency_stop', lang)} (Ctrl+C)")
            return AgentResult("emergency_stop", len(history), history, "Ctrl+C")
