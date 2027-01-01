import ntpath
import unittest
from unittest.mock import Mock, patch

from pawpilot.actions import Action, ActionError, parse_action
from pawpilot.apps import APPS, Candidate, resolve_launch
from pawpilot.executor import LaunchExecutor, launch_app
from pawpilot.safety import EmergencyStop


ENV = {"ProgramFiles": r"C:\Programs", "ProgramFiles(x86)": r"D:\Programs",
       "LOCALAPPDATA": r"C:\Local", "APPDATA": r"C:\User", "ProgramData": r"C:\Common"}
USER = ntpath.join(ENV["APPDATA"], r"Microsoft\Windows\Start Menu\Programs")
COMMON = ntpath.join(ENV["ProgramData"], r"Microsoft\Windows\Start Menu\Programs")


def windows(files=(), dirs=None):
    return dict(platform="win32", environ=ENV, exists=files.__contains__,
                listdir=lambda path: (dirs or {}).get(path, []))


class RegistryTests(unittest.TestCase):
    def test_registry_has_allowlisted_destinations(self):
        self.assertGreaterEqual(len(APPS), 27)
        for key, spec in APPS.items():
            with self.subTest(key=key):
                plan = list(resolve_launch(key, **windows()))
                self.assertTrue(plan)
                self.assertNotIn("regedit", repr(plan).lower())
                self.assertTrue(all(c.target.startswith("https://") for c in plan if c.kind == "web"))
                self.assertEqual(spec.key, key)
        self.assertEqual(list(resolve_launch("settings", **windows())),
                         [Candidate("protocol", "ms-settings:")])

    def test_exes_checked_in_all_install_roots(self):
        files = [ntpath.join(root, r"Tencent\Weixin\Weixin.exe")
                 for root in ENV.values() if root != ENV["ProgramData"]]
        plan = list(resolve_launch("wechat", **windows(files)))
        self.assertEqual([c.target for c in plan[:4]], files)
        self.assertIn(Candidate("exe", "Weixin.exe"), plan)

    def test_recursive_user_then_common_exact_shortcut_name(self):
        folder = ntpath.join(USER, "Video")
        sub = ntpath.join(folder, "Tools")
        dirs = {USER: ["Video", "uninstall bilibili.lnk", "Bilibili.url", "regedit.lnk"],
                folder: ["Tools"], sub: ["哔哩哔哩.LNK"],
                COMMON: ["BILIBILI.lnk", "Bilibili Update.lnk", r"..\Bilibili.lnk"]}
        path = r"C:\Local\Programs\bilibili\bilibili.exe"
        plan = list(resolve_launch("bilibili", **windows([path], dirs)))
        self.assertEqual(plan[0], Candidate("exe", path))
        self.assertEqual(plan[-3:], [
            Candidate("shortcut", ntpath.join(sub, "哔哩哔哩.LNK")),
            Candidate("shortcut", ntpath.join(COMMON, "BILIBILI.lnk")),
            Candidate("web", "https://www.bilibili.com")])
        self.assertTrue(all(c.kind == "exe" for c in plan[:-3]))

    def test_protocol_success_skips_disk(self):
        opener = Mock(return_value=True)
        target = launch_app("steam", opener=opener, platform="win32", environ=ENV,
                            exists=Mock(side_effect=AssertionError),
                            listdir=Mock(side_effect=AssertionError))
        self.assertEqual(target, "steam://open/main")
        opener.assert_called_once_with(Candidate("protocol", target))

    def test_failure_tries_next_candidate_until_accepted(self):
        opener = Mock(side_effect=[OSError(), False, True])
        path = ntpath.join(COMMON, "Steam.lnk")
        target = launch_app("steam", opener=opener, **windows(dirs={COMMON: ["Steam.lnk"]}))
        self.assertEqual(target, path)
        self.assertEqual([call.args[0].kind for call in opener.call_args_list],
                         ["protocol", "exe", "shortcut"])

    def test_browser_fallback_even_when_menu_unreadable(self):
        with patch("pawpilot.executor.os.startfile", create=True, side_effect=OSError()), \
                patch("pawpilot.executor.webbrowser.open", return_value=True) as browser:
            args = windows()
            args["listdir"] = Mock(side_effect=PermissionError)
            self.assertEqual(launch_app("bilibili", **args), "https://www.bilibili.com")
            browser.assert_called_once_with("https://www.bilibili.com")

    def test_dry_run_reports_candidates_without_opening(self):
        opener = Mock()
        result = launch_app("bilibili", dry_run=True, opener=opener, **windows())
        self.assertIn("bilibili.exe", result)
        self.assertIn("https://www.bilibili.com", result)
        opener.assert_not_called()

    def test_web_only_on_other_platforms_and_failure_is_explicit(self):
        self.assertEqual(launch_app("bilibili", platform="linux", opener=lambda _: True),
                         "https://www.bilibili.com")
        with self.assertRaisesRegex(RuntimeError, "Notepad"):
            launch_app("notepad", platform="linux", opener=Mock(side_effect=AssertionError))
        with self.assertRaisesRegex(RuntimeError, "GitHub"):
            launch_app("github", platform="linux", opener=lambda _: False)

    def test_no_arbitrary_launch_or_search_destination(self):
        with patch("pawpilot.executor._open") as opener:
            for name in ("regedit", "regedit.exe", "https://other.invalid", r"C:\file.exe"):
                with self.assertRaises(ValueError):
                    LaunchExecutor().execute(Action("launch", text=name))
                with self.assertRaises(ValueError):
                    launch_app(name)
            with self.assertRaises(ValueError):
                launch_app("settings", query="regedit")
            with self.assertRaises(ActionError):
                parse_action({"type": "launch", "text": "notepad"})
            opener.assert_not_called()

    def test_system_programs_use_systemroot_not_bare_names(self):
        # ShellExecute searches the current directory for a bare name, so a
        # stray notepad.exe beside PawPilot must never win over the real one.
        env = dict(ENV, SystemRoot=r"C:\Windows")
        args = dict(platform="win32", environ=env, exists=lambda _: False,
                    listdir=lambda _: [])
        self.assertEqual(list(resolve_launch("notepad", **args)),
                         [Candidate("exe", r"C:\Windows\System32\notepad.exe")])
        self.assertEqual(list(resolve_launch("explorer", **args)),
                         [Candidate("exe", r"C:\Windows\explorer.exe")])
        self.assertEqual(list(resolve_launch("powershell", **args)),
                         [Candidate("exe", r"C:\Windows\System32\WindowsPowerShell"
                                     r"\v1.0\powershell.exe")])

    def test_duplicate_candidates_are_tried_once(self):
        env = dict(ENV, LOCALAPPDATA=ENV["ProgramFiles"])
        path = ntpath.join(ENV["ProgramFiles"], r"bilibili\bilibili.exe")
        opener = Mock(side_effect=[OSError(), True])
        target = launch_app("bilibili", opener=opener, platform="win32",
                            environ=env, exists=path.__eq__,
                            listdir=lambda _: [])
        self.assertEqual(target, "bilibili.exe")
        self.assertEqual([call.args[0].target for call in opener.call_args_list],
                         [path, "bilibili.exe"])

    def test_stop_before_fallback(self):
        opener = Mock(return_value=False)
        with self.assertRaises(EmergencyStop):
            launch_app("steam", opener=opener, check_stop=Mock(side_effect=[None, EmergencyStop()]),
                       **windows())
        self.assertEqual(opener.call_count, 1)
