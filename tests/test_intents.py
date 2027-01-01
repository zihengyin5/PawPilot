import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from pawpilot.agent import Agent
from pawpilot.apps import APPS
from pawpilot.cli import main
from pawpilot.config import Config
from pawpilot.intents import parse_intent
from pawpilot.planner import Step, strategy_hint
from pawpilot.screen import Screenshot


class IntentTests(unittest.TestCase):
    def test_every_localized_label_opens_its_own_app(self):
        for key, spec in APPS.items():
            for text in ("open " + spec.en, "打开" + spec.zh, spec.ja + "を起動"):
                with self.subTest(text=text):
                    intent = parse_intent(text)
                    self.assertEqual(intent.app.key, key)
                    self.assertEqual(intent.remainder, "")
                    self.assertIsNone(intent.query)

    def test_aliases_and_polite_forms(self):
        for goal, key in [
            ("请帮我启动 B站。", "bilibili"), ("launch BILIBILI!", "bilibili"),
            ("start Twitter", "x"), ("Please open the calculator.", "calculator"),
            ("メモ帳を開いてください", "notepad"), ("設定を起動して", "settings"),
            ("開く YouTube", "youtube"), ("起動 電卓", "calculator"),
            ("打开微信", "wechat"), ("open notepad.exe", "notepad"),
        ]:
            with self.subTest(goal=goal):
                intent = parse_intent(goal)
                self.assertEqual(intent.app.key, key)
                self.assertFalse(intent.remainder)

    def test_remainder_and_negatives(self):
        for goal, rest in [("open notepad and type Hello!", "type Hello!"),
                           ("打开记事本，然后输入 Hello X", "输入 Hello X"),
                           ("メモ帳を開いて、Hello と入力", "Hello と入力")]:
            self.assertEqual(parse_intent(goal).remainder, rest)
        for goal in ("do not open settings", "打开word.docx", "open Xylophone",
                     "open Github.com", "メモ帳を開かないで", "open regedit",
                     "type open cmd", "open calc.exe.bat", "open chrome://settings"):
            self.assertIsNone(parse_intent(goal), goal)

    def test_search_boundaries(self):
        for goal in ("打开谷歌搜索天气", "打开B站后搜索天气", "open Google search 天气"):
            self.assertEqual(parse_intent(goal).query, "天气")
        for goal in ("打开B站搜索", "open YouTube and search for"):
            self.assertIsNone(parse_intent(goal).query)
        for goal in ("open notepad++", "open x-ray"):
            self.assertIsNone(parse_intent(goal))
        goal = 'open GitHub and search "A and B" then click the top result'
        intent = parse_intent(goal)
        self.assertEqual(intent.query, "A and B")
        self.assertEqual(intent.remainder, "click the top result")

    def test_search_urls_and_query_roundtrip(self):
        q = "C++ & 猫/犬?#=a%20"
        for goal, base in [
            ("打开哔哩哔哩并搜索 " + q, "https://search.bilibili.com/all?keyword="),
            ("open YouTube and search for " + q, "https://www.youtube.com/results?search_query="),
            ("Googleを開いて「" + q + "」を検索して", "https://www.google.com/search?q="),
            ("launch GitHub, then search " + q, "https://github.com/search?q="),
        ]:
            with self.subTest(goal=goal):
                intent = parse_intent(goal)
                self.assertEqual(intent.query, q)
                self.assertFalse(intent.remainder)
                url = intent.app.search_url(intent.query)
                self.assertTrue(url.startswith(base))
                self.assertEqual(parse_qs(urlsplit(url).query), {base.split("?")[1][:-1]: [q]})
                self.assertIn("%2B%2B", url)
                self.assertIn(q, intent.action().confirmation_text())

    def test_compound_product_names_are_not_the_registered_app(self):
        # QQ音乐/微信读书 are different products; opening QQ/WeChat for them
        # is the wrong app, so they must fall through to vision.
        for goal in ("打开QQ音乐", "打开微信读书", "打开哔哩哔哩漫画",
                     "打开微信支付", "QQ音乐を起動", "open YouTube Music"):
            self.assertIsNone(parse_intent(goal), goal)
        self.assertEqual(parse_intent("打开QQ").app.key, "qq")
        self.assertEqual(parse_intent("打开微信").app.key, "wechat")

    def test_polite_and_qualified_open_forms(self):
        for goal, key in [("我想打开B站", "bilibili"), ("能不能打开B站", "bilibili"),
                          ("可以打开微信吗", "wechat"), ("打开B站吧", "bilibili"),
                          ("请你打开记事本", "notepad"), ("打开Windows设置", "settings"),
                          ("打开Windows记事本", "notepad")]:
            with self.subTest(goal=goal):
                intent = parse_intent(goal)
                self.assertEqual(intent.app.key, key)
                self.assertFalse(intent.remainder)
        self.assertIsNone(parse_intent("打开windows"))
        self.assertIsNone(parse_intent("do not open settings"))

    def test_search_first_phrasings(self):
        for goal, key, query in [
                ("在B站搜索原神", "bilibili", "原神"), ("在B站上搜原神", "bilibili", "原神"),
                ("去油管搜索猫", "youtube", "猫"), ("用谷歌搜索天气", "google", "天气"),
                ("谷歌搜索天气", "google", "天气"), ("B站搜索原神", "bilibili", "原神"),
                ("在github上搜索pawpilot", "github", "pawpilot"),
                ("YouTubeで猫を検索して", "youtube", "猫"),
                ("search YouTube for cats", "youtube", "cats"),
                ("search on GitHub for pawpilot", "github", "pawpilot")]:
            with self.subTest(goal=goal):
                intent = parse_intent(goal)
                self.assertEqual((intent.app.key, intent.query), (key, query))
                self.assertFalse(intent.remainder)
        # In-app search and query-less search stay with vision.
        for goal in ("在微信里搜索张三", "在记事本里搜索hello", "在B站搜索",
                     "用谷歌搜索", "do not search bilibili for x"):
            self.assertIsNone(parse_intent(goal), goal)
        intent = parse_intent('在B站搜索"原神"然后点第一个')
        self.assertEqual((intent.query, intent.remainder), ("原神", "点第一个"))

    def test_cli_launch_and_search_do_not_initialize_vision(self):
        with patch("pawpilot.cli.OllamaClient") as checks, \
                patch("pawpilot.agent.OllamaClient") as client, \
                patch("pawpilot.cli.capture") as capture, \
                patch("pawpilot.executor._open", return_value=True) as opener, \
                redirect_stdout(io.StringIO()) as log:
            for goal in ("open Bilibili", "打开B站搜索小猫", "YouTubeを開く"):
                self.assertEqual(main(["--countdown", "0", "--yes", goal]), 0)
            checks.assert_not_called()
            client.assert_not_called()
            capture.assert_not_called()
            self.assertEqual(opener.call_count, 3)
            self.assertIn("search.bilibili.com/all?keyword=", log.getvalue())

    def test_cli_dry_run_never_launches_or_prompts(self):
        with patch("pawpilot.executor._open") as opener, patch("pawpilot.cli.capture") as capture, \
                patch("pawpilot.agent.OllamaClient") as client, redirect_stdout(io.StringIO()) as log:
            self.assertEqual(main(["--dry-run", "--lang", "ja", "open github and search a+b"]), 0)
            self.assertIn("プレビュー", log.getvalue())
            self.assertIn("https://github.com/search?q=a%2Bb", log.getvalue())
            for unused in (opener, capture, client):
                unused.assert_not_called()

    def test_mixed_goal_launch_precedes_capture_and_only_remainder_is_planned(self):
        events = []
        planner = Mock()
        planner.next_step.return_value = Step(True)
        agent = Agent(Config(countdown=0), planner,
                      lambda _: events.append("capture") or Screenshot(None, 10, 10),
                      confirm_fn=lambda a, m: events.append(m) or True, sleep_fn=lambda _: None,
                      print_fn=lambda _: None)
        with patch("pawpilot.executor.launch_app", side_effect=lambda *a, **k: events.append("open")), \
                patch("pawpilot.agent.PyAutoGuiExecutor"):
            self.assertEqual(agent.run("open notepad and type Hello").status, "done")
        self.assertEqual(events, ["risky", "open", "capture"])
        goal, history, _ = planner.next_step.call_args.args
        self.assertEqual(goal, "type Hello")
        self.assertIn("already open", strategy_hint(goal, history))
        self.assertIn("notepad", strategy_hint(goal, history))

    def test_banned_and_refused_goals_never_reach_vision_or_executor(self):
        confirm, capture, factory = Mock(return_value=False), Mock(), Mock()
        agent = Agent(Config(countdown=0), None, capture, factory, confirm_fn=confirm,
                      print_fn=lambda _: None)
        for goal in ("open regedit", "打开注册表编辑器", "レジストリエディターを起動",
                     "launch Bilibili and search for hello"):
            self.assertEqual(agent.run(goal).status, "stopped_by_user")
        confirm.assert_called_once()
        self.assertIn("hello", confirm.call_args.args[0].confirmation_text())
        capture.assert_not_called()
        factory.assert_not_called()

    def test_failed_launch_does_not_fall_back_to_vision(self):
        capture = Mock()
        agent = Agent(Config(countdown=0), None, capture, confirm_fn=lambda *_: True,
                      print_fn=lambda _: None)
        with patch("pawpilot.executor._open", return_value=False), \
                patch("pawpilot.agent.OllamaClient") as client:
            with self.assertRaisesRegex(RuntimeError, "GitHub"):
                agent.run("open GitHub and click the menu")
            client.assert_not_called()
            capture.assert_not_called()

    def test_stop_after_approval_prevents_launch(self):
        factory = Mock()
        agent = Agent(Config(countdown=0), None, Mock(), factory, confirm_fn=lambda *_: True,
                      print_fn=lambda _: None, stop_check=Mock(side_effect=[False, True]))
        self.assertEqual(agent.run("open settings").status, "emergency_stop")
        factory.assert_not_called()
