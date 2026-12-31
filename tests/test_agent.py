import unittest

from pawpilot.agent import Agent
from pawpilot.config import Config
from pawpilot.executor import DryRunExecutor
from pawpilot.planner import PlannerError, Verification, launch_sequence, parse_step
from pawpilot.screen import Screenshot


class FakeImage:
    size = (1280, 720)

    def save(self, buf, format=None):
        buf.write(b"png")


def shot(_max_width):
    return Screenshot(image=FakeImage(), screen_w=1920, screen_h=1080)


class ScriptedPlanner:
    def __init__(self, replies):
        self.replies = list(replies)

    def verify_click(self, goal, action, screenshot):
        return Verification(True, confidence=1.0)

    def next_step(self, goal, history, screenshot):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return parse_step(reply)


def make_agent(replies, confirm_fn=lambda a, m: True, **cfg_kwargs):
    cfg = Config(countdown=0, **cfg_kwargs)
    executor = DryRunExecutor(print_fn=lambda *_: None)
    agent = Agent(cfg, ScriptedPlanner(replies), shot,
                  lambda w, h: executor, confirm_fn=confirm_fn,
                  print_fn=lambda *_: None, sleep_fn=lambda _: None)
    return agent, executor


class TestAgent(unittest.TestCase):
    def test_happy_path(self):
        agent, executor = make_agent([
            '{"done": false, "reason": "click", "action": {"type": "click", "x": 500, "y": 500}}',
            '{"done": false, "reason": "type", "action": {"type": "type", "text": "hello"}}',
            '{"done": true, "reason": "finished"}',
        ])
        result = agent.run("write hello")
        self.assertEqual(result.status, "done")
        self.assertEqual(result.steps_taken, 2)
        self.assertEqual([a.type for a in executor.executed], ["click", "type"])

    def test_user_refusal_stops_before_execution(self):
        agent, executor = make_agent(
            ['{"action": {"type": "click", "x": 1, "y": 1}}'],
            confirm_fn=lambda a, m: False)
        result = agent.run("goal")
        self.assertEqual(result.status, "stopped_by_user")
        self.assertEqual(executor.executed, [])

    def test_max_steps(self):
        agent, _ = make_agent(
            ['{"action": {"type": "wait", "seconds": 1}}'] * 5, max_steps=3)
        self.assertEqual(agent.run("goal").status, "max_steps")

    def test_planner_failures_give_up(self):
        agent, _ = make_agent([PlannerError("bad")] * 3)
        self.assertEqual(agent.run("goal").status, "planner_failed")

    def test_planner_recovers_after_one_failure(self):
        agent, _ = make_agent([PlannerError("bad"), '{"done": true, "reason": "ok"}'])
        self.assertEqual(agent.run("goal").status, "done")


    def test_launch_sequence_is_one_direct_launch(self):
        steps = launch_sequence("open notepad and type hello pawpilot")
        self.assertEqual([(s.action.type, s.action.text) for s in steps],
                         [("launch", "notepad")])
        self.assertEqual(launch_sequence("click the OK button"), [])

    def test_forced_launch_runs_before_planner_is_consulted(self):
        # Regression: win+r launches opened the Registry Editor (icon
        # click, then Run-box history re-run). Launch is now one direct
        # internal step from code; the planner only sees step 2.
        agent, executor = make_agent([
            '{"done": false, "reason": "type hello", '
            '"action": {"type": "type", "text": "hello pawpilot"}}',
            '{"done": true, "reason": "finished"}',
        ])
        result = agent.run("open notepad and type hello pawpilot")
        self.assertEqual(result.status, "done")
        self.assertEqual(
            [(a.type, a.text) for a in executor.executed],
            [("launch", "notepad"), ("type", "hello pawpilot")])
        self.assertNotIn("click", [a.type for a in executor.executed])

    def test_refusal_of_forced_launch_stops(self):
        agent, executor = make_agent(
            ['{"done": true, "reason": "unreached"}'],
            confirm_fn=lambda a, m: False)  # refuse the launch
        result = agent.run("open notepad")
        self.assertEqual(result.status, "stopped_by_user")
        self.assertEqual(executor.executed, [])


if __name__ == "__main__":
    unittest.main()
