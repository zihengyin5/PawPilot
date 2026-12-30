"""App-launch mapping audit (regression: Settings opened Registry Editor).

Every quick-task goal in the GUI must resolve through APP_LAUNCH to the
right Windows Run command — in code, never via the model clicking icons.
Settings is the ms-settings: URI; regedit must never appear. Launch is
ONE direct internal step (subprocess/os.startfile) — the win+r variant
kept re-running the Run box's history entry ("regedit") when the pasted
URI missed the box between GUI confirm dialogs.
"""
import sys
import types
import unittest

from pawpilot.actions import LAUNCH_PROGRAMS, Action, ActionError, parse_action
from pawpilot.executor import PyAutoGuiExecutor
from pawpilot.gui import QUICK_TASKS
from pawpilot.planner import APP_LAUNCH, detect_app, launch_sequence


class TestSettingsMapping(unittest.TestCase):
    def test_settings_is_ms_settings_uri_never_regedit(self):
        for goal in ("打开设置", "打开系统设置", "open settings",
                     "open system settings"):
            self.assertEqual(detect_app(goal), "ms-settings:", goal)
        self.assertNotIn("regedit", APP_LAUNCH.values())
        self.assertNotIn("regedit", APP_LAUNCH)

    def test_settings_launch_is_one_direct_step_no_run_dialog(self):
        steps = launch_sequence("打开设置")
        self.assertEqual([(s.action.type, s.action.text) for s in steps],
                         [("launch", "ms-settings:")])

    def test_launch_is_internal_only_and_allowlisted(self):
        # Model output can never request a launch.
        with self.assertRaises(ActionError):
            parse_action({"type": "launch", "text": "regedit"})
        self.assertTrue(set(APP_LAUNCH.values()) <= LAUNCH_PROGRAMS)
        self.assertNotIn("regedit", LAUNCH_PROGRAMS)
        self.assertTrue(Action(type="launch", text="ms-settings:").is_risky)

    def test_executor_launch_uses_startfile_and_rejects_others(self):
        import pawpilot.executor as ex
        calls = []
        executor = object.__new__(PyAutoGuiExecutor)
        executor.gui = None
        old_platform, old_startfile = ex.sys.platform, getattr(ex.os, "startfile", None)
        ex.sys.platform = "win32"
        ex.os.startfile = lambda p: calls.append(p)
        try:
            executor.execute(Action(type="launch", text="ms-settings:"))
            with self.assertRaises(ValueError):
                executor.execute(Action(type="launch", text="regedit"))
        finally:
            ex.sys.platform = old_platform
            if old_startfile is None:
                del ex.os.startfile
            else:
                ex.os.startfile = old_startfile
        self.assertEqual(calls, ["ms-settings:"])


class TestAllMappings(unittest.TestCase):
    # goal -> exact program launched directly
    EXPECTED = {
        "打开记事本": "notepad", "open notepad": "notepad",
        "打开计算器": "calc", "open calculator": "calc",
        "打开画图": "mspaint", "open paint": "mspaint",
        "打开文件资源管理器": "explorer", "打开文件管理器": "explorer",
        "open file explorer": "explorer",
        "打开浏览器": "msedge", "open browser": "msedge",
        "打开chrome浏览器": "chrome", "open chrome": "chrome",
        "open edge": "msedge", "open firefox": "firefox",
        "open vscode": "code", "open vs code": "code",
        "open word": "winword", "open excel": "excel",
        "open powerpoint": "powerpnt",
        "打开设置": "ms-settings:", "打开控制面板": "control",
        "open control panel": "control",
        "打开任务管理器": "taskmgr", "open task manager": "taskmgr",
        "open cmd": "cmd", "打开命令提示符": "cmd",
        "open powershell": "powershell",
    }

    def test_every_mapping(self):
        for goal, program in self.EXPECTED.items():
            self.assertEqual(detect_app(goal), program, goal)

    def test_every_gui_quick_task_resolves_in_code(self):
        # No quick task may fall through to the model/icon hunting.
        for label, goal in QUICK_TASKS:
            self.assertIsNotNone(detect_app(goal), f"{label}: {goal}")
            self.assertEqual(len(launch_sequence(goal)), 1, label)

    def test_ascii_keywords_need_word_boundaries(self):
        self.assertIsNone(detect_app("open password manager"))
        self.assertIsNone(detect_app("open knowledge base"))
        self.assertIsNone(detect_app("click the settings icon"))


class TestTypeTextLayoutSafety(unittest.TestCase):
    """":" must be pasted, not typed — pyautogui.write assumes US layout."""

    def make_executor(self):
        calls = {"write": [], "hotkey": [], "copy": []}
        fake_gui = types.SimpleNamespace(
            write=lambda text, interval=0: calls["write"].append(text),
            hotkey=lambda *keys: calls["hotkey"].append(keys),
        )
        fake_clip = types.SimpleNamespace(
            copy=lambda text: calls["copy"].append(text))
        executor = object.__new__(PyAutoGuiExecutor)
        executor.gui = fake_gui
        executor.screen_w, executor.screen_h = 1920, 1080
        return executor, calls, fake_clip

    def test_colon_uri_is_pasted_exactly(self):
        executor, calls, fake_clip = self.make_executor()
        old = sys.modules.get("pyperclip")
        sys.modules["pyperclip"] = fake_clip
        try:
            executor._type_text("ms-settings:")
        finally:
            if old is None:
                del sys.modules["pyperclip"]
            else:
                sys.modules["pyperclip"] = old
        self.assertEqual(calls["copy"], ["ms-settings:"])
        self.assertEqual(calls["hotkey"], [("ctrl", "v")])
        self.assertEqual(calls["write"], [])

    def test_plain_program_names_still_typed(self):
        executor, calls, _ = self.make_executor()
        executor._type_text("notepad")
        self.assertEqual(calls["write"], ["notepad"])
        self.assertEqual(calls["copy"], [])


if __name__ == "__main__":
    unittest.main()
