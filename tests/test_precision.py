"""Deterministic click, launch and approval regressions. No real OS input."""
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from pawpilot.actions import Action, ActionError, parse_action
from pawpilot.executor import PyAutoGuiExecutor
from pawpilot.gui import QT_AVAILABLE
from pawpilot.planner import Planner, PlannerError, detect_app, parse_verification
from pawpilot.screen import Screenshot, crop_around
from tests.test_grounding import CLICK_NOTEPAD, ScriptedPlanner, make_agent, pil_shot

DONE = '{"done":true}'
OFFSET = '{"confidence":0.9,"on_target":false,"dx":12,"dy":-7}'


class PrecisionTests(unittest.TestCase):
    def test_launch_object_not_typed_content(self):
        for goal, expected in [
            ("请帮我打开记事本，输入任务管理器", "notepad"),
            ("open Edge and search for file explorer", "msedge"),
            ("打开谷歌浏览器，搜索设置", "chrome"),
            ("打开火狐浏览器", "firefox"),
            ("Please launch Microsoft Word", "winword"),
            ("不要打开设置", None), ("don't open calculator", None),
            ("open report in Word", None), ("open word.docx", None),
            ("type open cmd", None), ("open chrome://settings", None),
        ]:
            with self.subTest(goal=goal):
                self.assertEqual(detect_app(goal), expected)

    def test_no_grid_prompt(self):
        client = Mock()
        client.chat.return_value = DONE
        shot = pil_shot()
        Planner(client, "model", grid=False).next_step("goal", [], shot)
        self.assertIs(client.chat.call_args.kwargs["image"], shot.image)
        self.assertNotIn("grid", str(client.chat.call_args.args[1]).lower())

    def test_native_resolution_used_for_crop(self):
        shot = pil_shot()
        shot.original = Image.new("RGB", shot.size, "green")
        client = Mock()
        client.chat.return_value = '{"confidence":0.9,"on_target":true}'
        Planner(client, "model").verify_click("goal", Action("click", 0, 1000), shot)
        self.assertEqual(client.chat.call_args.kwargs["image"].getpixel((30, 30)),
                         (0, 128, 0))

    def test_corner_pixels_survive_crop(self):
        for x in (0, 1000):
            for y in (0, 1000):
                image = Image.new("RGB", (101, 81))
                point = Action("click", x, y)
                image.putpixel(point.to_pixels(*image.size), (0, 255, 0))
                crop, _ = crop_around(image, x, y, scale=1)
                self.assertEqual(crop.getpixel(point.to_pixels(*crop.size)), (0, 255, 0))

    def test_hidpi_mouse_space(self):
        executor = object.__new__(PyAutoGuiExecutor)
        executor.gui = Mock()
        executor.gui.size.return_value = (1440, 900)
        executor.screen_w, executor.screen_h = 2880, 1800
        self.assertEqual(executor._point(Action("click", 1000, 1000)), (1439, 899))

    def run_click(self, *answers):
        client = Mock()
        client.chat.side_effect = [CLICK_NOTEPAD, *answers, DONE]
        agent, executor = make_agent(Planner(client, "model"))
        agent.confirm_fn = Mock(return_value=True)
        result = agent.run("goal")
        self.assertEqual(result.status, "done")
        self.assertEqual(agent.confirm_fn.call_count, len(executor.executed))
        return executor.executed

    def test_corrected_click_needs_positive_second_pass(self):
        clicks = self.run_click(OFFSET, '{"confidence":0.9,"on_target":true}')
        self.assertEqual([(a.x, a.y) for a in clicks], [(212, 391)])
        self.assertFalse(self.run_click(OFFSET, OFFSET, OFFSET))

    def test_invalid_verdict_or_unavailable_blocks_click(self):
        for answer in ['{}', 'bad', TimeoutError(), '{"confidence":0.9,"on_target":true,"dx":2}',
                       '{"confidence":0.9,"on_target":false,"dx":141}', '{"confidence":0.9,"on_target":"true"}']:
            with self.subTest(answer=answer):
                self.assertFalse(self.run_click(answer))

    def test_repeated_failures_bounded(self):
        planner = ScriptedPlanner([CLICK_NOTEPAD] * 3)
        planner.verify_click = Mock(side_effect=TimeoutError())
        agent, executor = make_agent(planner)
        self.assertEqual(agent.run("goal").status, "stuck")
        self.assertFalse(executor.executed)

    def test_changed_after_confirmation(self):
        agent, executor = make_agent(ScriptedPlanner([CLICK_NOTEPAD, DONE]), verify_clicks=False)
        executor.check_live_target = True
        changed = pil_shot()
        changed.image.paste("white", (300, 340, 340, 380))
        agent.capture_fn = Mock(side_effect=[pil_shot(), changed, changed])
        result = agent.run("goal")
        self.assertFalse(executor.executed)
        self.assertEqual(result.history[0]["type"], "blocked")

    def test_small_local_change(self):
        agent, _ = make_agent(ScriptedPlanner([CLICK_NOTEPAD, DONE]), verify_clicks=False)
        changed = pil_shot()
        changed.image.paste("white", (314, 352, 326, 364))
        agent.capture_fn = Mock(side_effect=[pil_shot(), changed])
        result = agent.run("goal")
        self.assertIn("near target", result.history[0]["outcome"])

    def test_adjacent_icon_is_distinct(self):
        other = CLICK_NOTEPAD.replace("notepad", "mail").replace("200", "220")
        agent, executor = make_agent(ScriptedPlanner([CLICK_NOTEPAD, other, DONE]),
                                     verify_clicks=False)
        agent.run("goal")
        self.assertEqual(len(executor.executed), 2)

    def test_nonfinite_inputs(self):
        with self.assertRaises(PlannerError):
            parse_verification('{"confidence":0.9,"on_target":false,"dx":1e900}')
        for raw in [dict(type="click", x=float("nan"), y=20),
                    dict(type="scroll", amount=float("inf")),
                    dict(type="wait", seconds=float("nan"))]:
            with self.assertRaises(ActionError):
                parse_action(raw)

    def test_full_approval_text(self):
        action = Action("type", text="a" * 100 + "<end>")
        self.assertIn("<end>", action.confirmation_text())
        self.assertNotIn("<end>", action.describe())

    @unittest.skipUnless(QT_AVAILABLE, "requires Qt")
    def test_dialog_rejects_by_default_and_esc(self):
        from pawpilot.gui import QApplication, MainWindow, QMessageBox, Qt
        app = QApplication.instance() or QApplication([])
        window = MainWindow(lang="zh")

        def inspect(box):
            self.assertEqual(box.defaultButton().text(), "拒绝并停止")
            self.assertEqual(box.escapeButton(), box.defaultButton())
            self.assertEqual(box.textFormat(), Qt.TextFormat.PlainText)

        with patch.object(QMessageBox, "exec", inspect):
            window._on_confirm("<b>text</b>")
        window.close()
        app.processEvents()

    @unittest.skipUnless(QT_AVAILABLE, "requires Qt")
    def test_compact_layout_and_automatic_execution_warning(self):
        from pawpilot.gui import QApplication, MainWindow, QMessageBox
        app = QApplication.instance() or QApplication([])
        window = MainWindow(lang="zh")
        window.show()
        window.resize(window.minimumSize())
        app.processEvents()
        for button in window.quick_buttons:
            self.assertGreaterEqual(button.height(), button.sizeHint().height())
        window.step_buttons[1].click()
        self.assertEqual(window.steps_spin.value(), 51)
        window.step_buttons[0].click()
        self.assertEqual(window.steps_spin.value(), 50)
        window.confirm_combo.setCurrentIndex(window.confirm_combo.findData("never"))
        window.goal_edit.setText("打开设置")
        def inspect(box):
            self.assertEqual(box.icon(), QMessageBox.Icon.Warning)
            self.assertEqual(box.defaultButton().text(), "取消")
            self.assertEqual(box.escapeButton(), box.defaultButton())
            self.assertIn("直接点击", box.text())

        with patch.object(QMessageBox, "exec", inspect), patch.object(window, "_ask", wraps=window._ask) as warn:
            window._start()
        warn.assert_called_once()
        self.assertIsNone(window.worker)
        window.close()
