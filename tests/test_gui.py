"""GUI tests: pure helpers run anywhere; Qt tests run offscreen if present."""
import os
import threading
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pawpilot.actions import Action
from pawpilot.agent import Agent, AgentResult
from pawpilot.config import Config
from pawpilot.executor import DryRunExecutor
from pawpilot.gui import (
    QT_AVAILABLE, ConfirmGate, build_gui_config, format_result, validate_goal,
)
from pawpilot.planner import parse_step
from pawpilot.screen import Screenshot


class TestGuiHelpers(unittest.TestCase):
    def test_build_config(self):
        cfg = build_gui_config(" qwen2.5vl:7b ", "always", True, 10,
                               base=Config())
        self.assertEqual(cfg.model, "qwen2.5vl:7b")
        self.assertEqual(cfg.confirm_mode, "always")
        self.assertTrue(cfg.dry_run)
        self.assertEqual(cfg.max_steps, 10)

    def test_build_config_rejects_bad_mode_and_empty_model(self):
        with self.assertRaises(ValueError):
            build_gui_config("m", "sometimes", base=Config())
        with self.assertRaises(ValueError):
            build_gui_config("  ", base=Config())

    def test_validate_goal(self):
        self.assertEqual(validate_goal("  open notepad "), "open notepad")
        with self.assertRaises(ValueError):
            validate_goal("   ")

    def test_format_result(self):
        self.assertIn("完成", format_result(AgentResult("done", 3)))
        self.assertIn("boom", format_result(
            AgentResult("error", 0, [], "boom")))


class TestConfirmGate(unittest.TestCase):
    def test_non_risky_never_asks(self):
        gate = ConfirmGate(lambda desc: self.fail("should not ask"))
        self.assertTrue(gate(Action(type="wait", seconds=1), "risky"))
        self.assertTrue(gate(Action(type="click", x=1, y=1), "never"))

    def test_allow_and_deny(self):
        seen = []
        gate = ConfirmGate(lambda desc: (seen.append(desc),
                                         gate.resolve(True)))
        self.assertTrue(gate(Action(type="click", x=5, y=6,
                                    target="ok button"), "risky"))
        self.assertIn("ok button", seen[0])
        gate2 = ConfirmGate(lambda desc: gate2.resolve(False))
        self.assertFalse(gate2(Action(type="type", text="hi"), "risky"))

    def test_stop_releases_pending_question_as_no(self):
        asked = threading.Event()
        gate = ConfirmGate(lambda desc: asked.set())
        outcome = []
        worker = threading.Thread(
            target=lambda: outcome.append(
                gate(Action(type="click", x=1, y=1), "risky")))
        worker.start()
        self.assertTrue(asked.wait(2))
        gate.stop()  # GUI stop button while dialog is open
        worker.join(2)
        self.assertEqual(outcome, [False])
        # Later questions fail closed without asking again.
        self.assertFalse(gate(Action(type="click", x=1, y=1), "risky"))

    def test_sleep_is_interruptible(self):
        gate = ConfirmGate(lambda desc: None)
        gate.stop()
        gate.sleep(30)  # returns at once, does not block the test


class _Planner:
    def __init__(self, replies):
        self.replies = list(replies)

    def next_step(self, goal, history, screenshot):
        return parse_step(self.replies.pop(0))


def _shot(_width):
    class Img:
        size = (1280, 720)
    return Screenshot(image=Img(), screen_w=1920, screen_h=1080)


class TestAgentStopCheck(unittest.TestCase):
    def _agent(self, stop_check):
        executor = DryRunExecutor(print_fn=lambda *_: None)
        agent = Agent(
            Config(countdown=0),
            _Planner(['{"action": {"type": "click", "x": 1, "y": 1}}',
                      '{"done": true, "reason": "ok"}']),
            _shot, lambda w, h: executor,
            confirm_fn=lambda a, m: True, print_fn=lambda *_: None,
            sleep_fn=lambda _: None, stop_check=stop_check)
        return agent, executor

    def test_stop_before_first_step_executes_nothing(self):
        agent, executor = self._agent(lambda: True)
        result = agent.run("write hello")
        self.assertEqual(result.status, "emergency_stop")
        self.assertEqual(executor.executed, [])

    def test_stop_after_confirm_blocks_execution(self):
        calls = {"n": 0}

        def stop_check():
            calls["n"] += 1
            return calls["n"] > 1  # pass step start, stop before execute

        agent, executor = self._agent(stop_check)
        result = agent.run("write hello")
        self.assertEqual(result.status, "emergency_stop")
        self.assertEqual(executor.executed, [])


@unittest.skipUnless(QT_AVAILABLE, "PySide6 not installed")
class TestQtWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_window_has_all_controls(self):
        from pawpilot.gui import MainWindow
        win = MainWindow()
        self.assertTrue(win.goal_edit.placeholderText())
        self.assertEqual(win.model_combo.currentText(), "qwen2.5vl:7b")
        self.assertTrue(win.model_combo.isEditable())
        self.assertEqual(win.confirm_combo.currentData(), "risky")
        self.assertTrue(win.start_btn.isEnabled())
        self.assertFalse(win.stop_btn.isEnabled())
        self.assertTrue(win.log_view.isReadOnly())
        win.close()

    def test_empty_goal_warns_instead_of_starting(self):
        from unittest.mock import patch
        from pawpilot.gui import MainWindow
        win = MainWindow()
        with patch("pawpilot.gui.QMessageBox.warning") as warn:
            win._start()
        warn.assert_called_once()
        self.assertIsNone(win.worker)
        win.close()

    def test_confirm_dialog_resolves_worker_gate(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox
        from pawpilot.gui import AgentWorker, MainWindow
        win = MainWindow()
        win.worker = AgentWorker("goal", Config(countdown=0), parent=win)
        answers = []
        thread = threading.Thread(target=lambda: answers.append(
            win.worker.gate(Action(type="click", x=1, y=2), "risky")))
        # The gate's ask_fn emits a signal; deliver it on this thread.
        win.worker.confirm_requested.connect(win._on_confirm)
        with patch.object(QMessageBox, "exec", return_value=0), \
                patch.object(QMessageBox, "clickedButton",
                             lambda box: box.buttons()[0]):  # 允许
            thread.start()
            for _ in range(100):
                self.app.processEvents()
                if answers:
                    break
                threading.Event().wait(0.02)
        thread.join(2)
        self.assertEqual(answers, [True])
        win.worker = None
        win.close()


class TestBuildScript(unittest.TestCase):
    def test_build_command_is_onefile_windowed(self):
        import build_gui
        cmd = build_gui.build_command(python="python")
        self.assertIn("--onefile", cmd)
        self.assertIn("--windowed", cmd)
        self.assertTrue(cmd[-1].endswith("pawpilot_gui.py"))


if __name__ == "__main__":
    unittest.main()
