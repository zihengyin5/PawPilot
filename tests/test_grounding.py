import unittest
from unittest.mock import Mock, patch

from PIL import Image

from pawpilot.actions import ActionError, parse_action
from pawpilot.agent import Agent
from pawpilot.cli import build_parser, config_from_args
from pawpilot.config import Config
from pawpilot.executor import DryRunExecutor
from pawpilot.planner import (Planner, PlannerError, Verification, detect_app, parse_step,
                              parse_verification, strategy_hint)
from pawpilot.screen import (Screenshot, annotate_grid, change_ratio,
                             crop_around, fingerprint)


def pil_shot(_max_width=1600):
    return Screenshot(image=Image.new("RGB", (1600, 900), (30, 30, 40)),
                      screen_w=2560, screen_h=1440)


class ScriptedPlanner:
    def __init__(self, replies, verification=None):
        self.replies = list(replies)
        self.verification = verification

    def next_step(self, goal, history, screenshot):
        return parse_step(self.replies.pop(0))

    def verify_click(self, goal, action, screenshot):
        return self.verification


def make_agent(planner, **cfg_kwargs):
    cfg = Config(countdown=0, **cfg_kwargs)
    executor = DryRunExecutor(print_fn=lambda *_: None)
    agent = Agent(cfg, planner, pil_shot, lambda w, h: executor,
                  confirm_fn=lambda a, m: True,
                  print_fn=lambda *_: None, sleep_fn=lambda _: None)
    return agent, executor


CLICK_NOTEPAD = ('{"reason": "click icon", "target": "notepad icon",'
                 ' "action": {"type": "click", "x": 200, "y": 398}}')


class TestGridAndCrop(unittest.TestCase):
    def test_grid_overlay_draws_lines_and_labels(self):
        img = Image.new("RGB", (1000, 500), (0, 0, 0))
        out = annotate_grid(img)
        self.assertEqual(out.size, img.size)
        self.assertEqual(img.getpixel((500, 250)), (0, 0, 0))  # original untouched
        self.assertEqual(out.getpixel((500, 250)), (255, 0, 255))  # major line
        top_strip = [out.getpixel((x, y)) for x in range(500, 550)
                     for y in range(0, 22)]
        self.assertIn((255, 255, 0), top_strip)  # x=500 label drawn

    def test_crop_around_crosshair_and_clamp(self):
        img = Image.new("RGB", (1600, 900), (10, 10, 10))
        crop, box = crop_around(img, 200, 398)
        self.assertEqual(box, (60, 258, 340, 538))
        self.assertGreater(crop.size[0], 448)  # upscaled
        reds = sum(n for n, color in crop.getcolors(crop.width * crop.height)
                   if color == (255, 0, 0))
        self.assertGreater(reds, 20)  # crosshair drawn
        _, edge_box = crop_around(img, 0, 1000)
        self.assertEqual(edge_box, (0, 860, 140, 1000))

    def test_fingerprint_change_ratio(self):
        a = fingerprint(Image.new("RGB", (800, 450), (0, 0, 0)))
        b = fingerprint(Image.new("RGB", (800, 450), (0, 0, 0)))
        c = fingerprint(Image.new("RGB", (800, 450), (255, 255, 255)))
        self.assertEqual(change_ratio(a, b), 0.0)
        self.assertEqual(change_ratio(a, c), 1.0)
        self.assertIsNone(change_ratio(None, c))


class TestPlannerGrounding(unittest.TestCase):
    def test_detect_app_and_keyboard_hint(self):
        self.assertEqual(detect_app("open notepad and type hello"), "notepad")
        self.assertEqual(detect_app("打开记事本"), "notepad")
        self.assertIsNone(detect_app("click the OK button"))
        hint = strategy_hint("open notepad and type hello", [])
        self.assertIn("Do NOT click", hint)
        done_hint = strategy_hint("open notepad", [
            {"action": "launch 'notepad' (direct, no Run dialog)",
             "type": "launch"}])
        self.assertIn("already launched", done_hint)

    def test_repeated_click_hint(self):
        history = [{"action": "click", "type": "click", "target": "notepad icon"},
                   {"action": "click", "type": "click", "target": "notepad icon"}]
        self.assertIn("BLOCKED", strategy_hint("do thing", history))

    def test_parse_step_target_and_verification(self):
        step = parse_step(CLICK_NOTEPAD)
        self.assertEqual(step.target, "notepad icon")
        self.assertEqual(step.action.target, "notepad icon")
        self.assertIn("notepad icon", step.action.describe())
        with self.assertRaises(PlannerError):
            parse_verification('{"on_target": false, "confidence": 1, "dx": 999, "dy": -40}')

    def test_run_key_aliases_rejected(self):
        for text in ["windows+r", "super + r", "winleft+r", "winright+r", "meta+r"]:
            with self.assertRaises(ActionError):
                parse_action({"type": "hotkey", "text": text})
        self.assertEqual(parse_action({"type": "hotkey", "text": "super+d"}).text, "win+d")

    def test_planner_sends_grid_and_hint_and_verifies_on_crop(self):
        calls = []

        class FakeClient:
            def chat(self, model, messages, image=None):
                calls.append((messages, image))
                if "crosshair" in messages[-1]["content"]:
                    return '{"on_target": false, "confidence": 0.9, "dx": 25, "dy": -60, "reason": "icon above"}'
                return CLICK_NOTEPAD

        planner = Planner(FakeClient(), "qwen2.5vl:7b")
        shot = pil_shot()
        step = planner.next_step("open notepad", [], shot)
        msgs, shown = calls[0]
        self.assertNotIn("win+r", str(msgs))
        self.assertIn("Do NOT click", msgs[-1]["content"])
        self.assertNotEqual(shown.getpixel((800, 450)), (30, 30, 40))  # grid
        ver = planner.verify_click("open notepad", step.action, shot)
        self.assertEqual((ver.dx, ver.dy), (25, -60))
        crop_msgs, crop = calls[1]
        self.assertIn("notepad icon", crop_msgs[-1]["content"])
        self.assertNotEqual(crop.size, shot.image.size)


class TestAgentAntiMiss(unittest.TestCase):
    def test_third_click_same_target_blocked_then_keyboard(self):
        planner = ScriptedPlanner([
            CLICK_NOTEPAD, CLICK_NOTEPAD, CLICK_NOTEPAD,
            '{"reason": "switch", "action": {"type": "hotkey", "text": "alt+tab"}}',
            '{"done": true, "reason": "open"}',
        ])
        # No verify_click on this stub path: remove to skip verification.
        planner.verify_click = None
        agent, executor = make_agent(planner, verify_clicks=False)
        result = agent.run("click the notepad icon")
        self.assertEqual(result.status, "done")
        # Click 1 executes; the screen does not change, so clicks 2 and 3
        # at the same spot are blocked and the planner switches to alt+tab.
        self.assertEqual([a.type for a in executor.executed],
                         ["click", "hotkey"])
        blocked = [h for h in result.history if h.get("type") == "blocked"]
        self.assertEqual(len(blocked), 2)
        self.assertIn("keyboard", blocked[0]["reason"])

    def test_repeat_limit_blocks_even_when_screen_changes(self):
        planner = ScriptedPlanner([CLICK_NOTEPAD] * 3 + ['{"done": true}'])
        cfg = Config(countdown=0, verify_clicks=False)
        executor = DryRunExecutor(print_fn=lambda *_: None)
        shades = iter([(0, 0, 0), (255, 255, 255)] * 4)
        agent = Agent(cfg, planner,
                      lambda _w: Screenshot(
                          Image.new("RGB", (800, 450), next(shades)), 1920, 1080),
                      lambda w, h: executor, confirm_fn=lambda a, m: True,
                      print_fn=lambda *_: None, sleep_fn=lambda _: None)
        result = agent.run("goal")
        self.assertEqual(result.status, "done")
        self.assertEqual(len(executor.executed), 2)  # 3rd blocked by limit

    def test_verify_correction_applied_before_click(self):
        planner = ScriptedPlanner(
            [CLICK_NOTEPAD, '{"done": true}'],
            verification=Verification(False, dx=25, dy=-60, reason="icon above"))
        planner.verify_click = Mock(side_effect=[planner.verification, Verification(True)])
        agent, executor = make_agent(planner)
        self.assertEqual(agent.run("click the notepad icon").status, "done")
        self.assertEqual((executor.executed[0].x, executor.executed[0].y),
                         (225, 338))

    def test_verify_off_target_blocks_click(self):
        planner = ScriptedPlanner(
            [CLICK_NOTEPAD, '{"done": true}'],
            verification=Verification(False, 0, 0, "target not in crop"))
        agent, executor = make_agent(planner)
        self.assertEqual(agent.run("click the notepad icon").status, "done")
        self.assertEqual(executor.executed, [])

    def test_no_visible_change_recorded_and_repeat_blocked(self):
        other = ('{"target": "other icon",'
                 ' "action": {"type": "click", "x": 210, "y": 400}}')
        planner = ScriptedPlanner([CLICK_NOTEPAD, other, '{"done": true}'])
        agent, executor = make_agent(planner, verify_clicks=False)
        result = agent.run("goal")
        self.assertEqual(result.status, "done")
        self.assertEqual(len(executor.executed), 1)  # second click blocked
        self.assertEqual(result.history[0]["outcome"], "NO visible change")

    def test_cli_grounding_flags(self):
        cfg = config_from_args(build_parser().parse_args(["goal"]))
        self.assertTrue(cfg.grid)
        self.assertTrue(cfg.verify_clicks)
        self.assertEqual(cfg.max_image_width, 1600)
        self.assertEqual(cfg.max_repeat_clicks, 2)
        cfg2 = config_from_args(build_parser().parse_args(
            ["--no-grid", "--no-verify", "--image-width", "1920",
             "--repeat-limit", "3", "goal"]))
        self.assertFalse(cfg2.grid)
        self.assertFalse(cfg2.verify_clicks)
        self.assertEqual(cfg2.max_image_width, 1920)
        self.assertEqual(cfg2.max_repeat_clicks, 3)


class TestCorrectionLoop(unittest.TestCase):
    def test_two_corrections_recrop_and_only_confirm_final_point(self):
        client = Mock()
        client.chat.side_effect = [
            CLICK_NOTEPAD,
            '{"on_target":false,"dx":20,"dy":-10,"confidence":0.8}',
            '{"on_target":false,"dx":3,"dy":4,"confidence":0.7}',
            '{"on_target":true,"confidence":0.5}',
            '{"done":true}',
        ]
        agent, executor = make_agent(Planner(client, "fake"))
        agent.confirm_fn = Mock(return_value=True)
        with patch("pawpilot.planner.crop_around", wraps=crop_around) as crop:
            self.assertEqual(agent.run("goal").status, "done")
        self.assertEqual([c.args[1:3] for c in crop.call_args_list],
                         [(200, 398), (220, 388), (223, 392)])
        self.assertEqual([(a.x, a.y) for a in executor.executed], [(223, 392)])
        agent.confirm_fn.assert_called_once_with(executor.executed[0], "risky")

    def test_vetoes_before_approval_and_replans(self):
        for verdicts in [
            [Verification(True, visible=False)],
            [Verification(True, reason="target not visible")],
            [Verification(True, confidence=.49)],
            [Verification(False, dx=2), Verification(True, confidence=.2)],
            [Verification(False, dx=3, visible=False)],
            [Verification(False, dx=141)],
            [Verification(False, dx=120), Verification(False, dx=22)],
            [Verification(False, dx=3), Verification(False, dx=-3)],
            [Verification(False, dx=3)] * 3,
        ]:
            with self.subTest(verdicts=verdicts):
                planner = ScriptedPlanner([CLICK_NOTEPAD, '{"done":true}'])
                planner.verify_click = Mock(side_effect=verdicts)
                agent, executor = make_agent(planner)
                agent.confirm_fn = Mock()
                result = agent.run("goal")
                self.assertEqual(result.status, "done")
                self.assertEqual(result.history[0]["type"], "blocked")
                self.assertEqual(planner.verify_click.call_count, len(verdicts))
                agent.confirm_fn.assert_not_called()
                self.assertFalse(executor.executed)

    def test_missing_verifier_blocks_instead_of_skipping(self):
        planner = ScriptedPlanner([CLICK_NOTEPAD, '{"done":true}'])
        planner.verify_click = None
        agent, executor = make_agent(planner)
        agent.confirm_fn = Mock()
        result = agent.run("goal")
        self.assertEqual(result.history[0]["type"], "blocked")
        agent.confirm_fn.assert_not_called()
        self.assertFalse(executor.executed)

    def test_invalid_confidence_fails_closed(self):
        for answer in ('{"on_target":true}', '{"on_target":true,"confidence":true}',
                       '{"on_target":true,"confidence":1.1}', '{"on_target":true,"confidence":NaN}',
                       '{"on_target":true,"confidence":0.9,"visible":"yes"}'):
            with self.assertRaises(PlannerError):
                parse_verification(answer)

    def test_crop_has_fine_labelled_grid(self):
        crop, _ = crop_around(pil_shot().image, 500, 500)
        colors = {color for count, color in crop.getcolors(crop.width * crop.height)}
        self.assertIn((255, 255, 0), colors)
        self.assertIn((0, 255, 255), colors)
        self.assertIn((255, 0, 0), colors)
        self.assertEqual(crop.getpixel((crop.width // 2, crop.height // 2)), (30, 30, 40))


if __name__ == "__main__":
    unittest.main()
