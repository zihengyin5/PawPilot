import unittest

from pawpilot.planner import Planner, PlannerError, parse_step
from pawpilot.screen import Screenshot


class FakeImage:
    size = (1280, 720)

    def save(self, buf, format=None):
        buf.write(b"png")


class FakeClient:
    def __init__(self, reply):
        self.reply = reply
        self.seen = None

    def chat(self, model, messages, image=None):
        self.seen = (model, messages, image)
        return self.reply


class TestParseStep(unittest.TestCase):
    def test_plain_and_fenced_json(self):
        s = parse_step('{"done": false, "reason": "open it",'
                       ' "action": {"type": "click", "x": 1, "y": 2}}')
        self.assertFalse(s.done)
        self.assertEqual(s.action.type, "click")
        s2 = parse_step('```json\n{"done": true, "reason": "finished"}\n```')
        self.assertTrue(s2.done)

    def test_prose_around_json(self):
        s = parse_step('Sure! {"done": true, "reason": "ok"} hope that helps')
        self.assertTrue(s.done)

    def test_rejects_garbage(self):
        for raw in ("", "no json here", '{"done": false}',
                    '{"action": {"type": "explode"}}', "[1,2]"):
            with self.assertRaises(PlannerError, msg=raw):
                parse_step(raw)


class TestPlanner(unittest.TestCase):
    def test_sends_goal_history_and_image(self):
        client = FakeClient('{"done": true, "reason": "done"}')
        planner = Planner(client, "qwen2.5vl:7b")
        shot = Screenshot(image=FakeImage(), screen_w=2560, screen_h=1440)
        step = planner.next_step("open notepad", [{"action": "click", "reason": "x"}], shot)
        self.assertTrue(step.done)
        model, messages, image = client.seen
        self.assertEqual(model, "qwen2.5vl:7b")
        self.assertIs(image, shot.image)
        self.assertIn("open notepad", messages[-1]["content"])
        self.assertIn("2560x1440", messages[-1]["content"])


if __name__ == "__main__":
    unittest.main()
