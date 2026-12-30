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
    GOAL_EXAMPLES, QT_AVAILABLE, QUICK_TASKS, ConfirmGate,
    build_gui_config, cpu_percent, format_overlay, format_result,
    parse_nvidia_smi, validate_goal,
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


class TestStatsHelpers(unittest.TestCase):
    def test_parse_nvidia_smi(self):
        stats = parse_nvidia_smi("62, 5222, 8188\n")
        self.assertEqual(stats["gpu"], 62)
        self.assertAlmostEqual(stats["vram_used_gb"], 5.1, places=1)
        self.assertAlmostEqual(stats["vram_total_gb"], 8.0, places=1)
        self.assertIsNone(parse_nvidia_smi(""))
        self.assertIsNone(parse_nvidia_smi("garbage"))
        self.assertIsNone(parse_nvidia_smi("62, 5222, 0"))

    def test_cpu_percent_and_overlay_format(self):
        self.assertEqual(cpu_percent((0, 0), (25, 100)), 25)
        self.assertIsNone(cpu_percent(None, (1, 2)))
        self.assertIsNone(cpu_percent((5, 5), (5, 5)))
        labels = format_overlay({"gpu": 62.4, "vram_used_gb": 5.1,
                                 "vram_total_gb": 8.0, "cpu": 18.0})
        self.assertEqual(labels, {"gpu": "GPU 62%", "vram": "VRAM 5.1/8GB",
                                  "cpu": "CPU 18%"})
        unknown = format_overlay({"gpu": None, "vram_used_gb": None,
                                  "vram_total_gb": None, "cpu": None})
        self.assertEqual(unknown, {"gpu": "GPU --", "vram": "VRAM --",
                                   "cpu": "CPU --"})

@unittest.skipUnless(QT_AVAILABLE, "PySide6 not installed")
class TestQtCleanStyle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_no_logo_decoration_and_stats_and_status(self):
        from pawpilot.gui import MainWindow
        win = MainWindow()
        # No logo / paw / dock decoration.
        self.assertFalse(hasattr(win, "paw_badge"))
        self.assertFalse(hasattr(win, "paw_cursor"))
        self.assertFalse(hasattr(win, "dock_buttons"))
        self.assertNotIn("🐾", win.windowTitle())
        self.assertEqual(win.gpu_label.text(), "GPU --")
        self.assertIn("就绪", win.status_pill.text())
        win._on_stats({"gpu": 62.0, "vram_used_gb": 5.1,
                       "vram_total_gb": 8.0, "cpu": 18.0})
        self.assertEqual(win.gpu_label.text(), "GPU 62%")
        self.assertEqual(win.vram_bar.value(), 63)
        win._set_running(True)
        self.assertIn("运行中", win.status_pill.text())
        win._set_running(False)
        self.assertIn("就绪", win.status_pill.text())
        win.close()


class TestQuickTasks(unittest.TestCase):
    def test_quick_tasks_are_chinese_and_unique(self):
        self.assertGreaterEqual(len(QUICK_TASKS), 4)
        goals = [goal for _label, goal in QUICK_TASKS]
        self.assertEqual(len(goals), len(set(goals)))
        for label, goal in QUICK_TASKS:
            self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in label))
            self.assertTrue(goal.startswith("打开"))
            self.assertTrue(all(ord(ch) < 0x1F300 for ch in label))
        # Chinese examples lead.
        self.assertTrue(GOAL_EXAMPLES[0].startswith("打开"))

    def test_launcher_bat_double_click(self):
        import pathlib
        bat = pathlib.Path(__file__).resolve().parent.parent / "PawPilot.bat"
        text = bat.read_text(encoding="utf-8")
        self.assertIn("pawpilot_gui.py", text)
        self.assertIn("requirements-gui.txt", text)  # first-run install
        self.assertIn("%~dp0", text)                 # runs from anywhere


@unittest.skipUnless(QT_AVAILABLE, "PySide6 not installed")
class TestQtQuickStart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_quick_button_fills_goal_and_starts(self):
        from unittest.mock import patch
        from pawpilot.gui import MainWindow
        win = MainWindow()
        self.assertEqual(len(win.quick_buttons), len(QUICK_TASKS))
        self.assertEqual(win.start_btn.text(), "开始")
        with patch.object(win, "_start") as start:
            win.quick_buttons[0].click()
        self.assertEqual(win.goal_edit.text(), QUICK_TASKS[0][1])
        start.assert_called_once()
        win._set_running(True)
        self.assertFalse(any(b.isEnabled() for b in win.quick_buttons))
        win._set_running(False)
        self.assertTrue(all(b.isEnabled() for b in win.quick_buttons))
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


class TestNoFlicker(unittest.TestCase):
    def test_nvidia_smi_no_console_window_on_windows(self):
        from unittest import mock
        import pawpilot.gui as gui
        fake = mock.Mock(stdout="10, 1024, 8192\n")
        with mock.patch.object(gui.os, "name", "nt"), \
                mock.patch.object(gui.subprocess, "CREATE_NO_WINDOW",
                                  0x08000000, create=True), \
                mock.patch.object(gui.subprocess, "run",
                                  return_value=fake) as run:
            gui.collect_stats()
        self.assertEqual(run.call_args.kwargs.get("creationflags"),
                         0x08000000)
