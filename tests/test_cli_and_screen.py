import unittest

from PIL import Image

from pawpilot.cli import build_parser, config_from_args
from pawpilot.config import Config
from pawpilot.executor import DryRunExecutor
from pawpilot.actions import parse_action
from pawpilot.screen import downscale


class TestCli(unittest.TestCase):
    def test_defaults_are_safe(self):
        cfg = config_from_args(build_parser().parse_args(["open", "notepad"]))
        self.assertEqual(cfg.confirm_mode, "risky")
        self.assertFalse(cfg.dry_run)
        self.assertEqual(cfg.model, "qwen2.5vl:7b")

    def test_yes_and_dry_run(self):
        cfg = config_from_args(build_parser().parse_args(
            ["--yes", "--dry-run", "--model", "llava:7b", "goal"]))
        self.assertEqual(cfg.confirm_mode, "never")
        self.assertTrue(cfg.dry_run)
        self.assertEqual(cfg.model, "llava:7b")

    def test_config_validation(self):
        with self.assertRaises(ValueError):
            Config(confirm_mode="sometimes").validate()
        with self.assertRaises(ValueError):
            Config(max_steps=0).validate()


class TestScreenAndDryRun(unittest.TestCase):
    def test_downscale(self):
        img = Image.new("RGB", (2560, 1440))
        self.assertEqual(downscale(img, 1280).size, (1280, 720))
        small = Image.new("RGB", (800, 600))
        self.assertEqual(downscale(small, 1280).size, (800, 600))

    def test_dry_run_records_without_touching_os(self):
        lines = []
        ex = DryRunExecutor(1920, 1080, print_fn=lines.append)
        ex.execute(parse_action({"type": "click", "x": 500, "y": 500}))
        self.assertEqual(len(ex.executed), 1)
        self.assertIn("dry-run", lines[0])
        self.assertIn("(960, 540)", lines[0])


if __name__ == "__main__":
    unittest.main()
