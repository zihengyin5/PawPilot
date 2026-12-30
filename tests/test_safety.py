import os
import tempfile
import unittest

from pawpilot.actions import parse_action
from pawpilot.safety import (EmergencyStop, check_stop_file, confirm,
                             countdown, needs_confirmation)

CLICK = parse_action({"type": "click", "x": 1, "y": 1})
WAIT = parse_action({"type": "wait", "seconds": 1})


class TestSafety(unittest.TestCase):
    def test_modes(self):
        self.assertTrue(needs_confirmation(CLICK, "risky"))
        self.assertFalse(needs_confirmation(WAIT, "risky"))
        self.assertTrue(needs_confirmation(WAIT, "always"))
        self.assertFalse(needs_confirmation(CLICK, "never"))

    def test_confirm_answers(self):
        self.assertTrue(confirm(CLICK, "risky", input_fn=lambda _: "y"))
        self.assertTrue(confirm(CLICK, "risky", input_fn=lambda _: " YES "))
        self.assertFalse(confirm(CLICK, "risky", input_fn=lambda _: ""))
        self.assertFalse(confirm(CLICK, "risky", input_fn=lambda _: "n"))
        self.assertTrue(confirm(WAIT, "risky", input_fn=lambda _: "n"))  # no prompt needed

    def test_stop_file(self):
        check_stop_file(None)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "STOP")
            check_stop_file(path)  # absent: fine
            open(path, "w").close()
            with self.assertRaises(EmergencyStop):
                check_stop_file(path)

    def test_countdown_interrupt(self):
        def boom(_):
            raise KeyboardInterrupt
        with self.assertRaises(EmergencyStop):
            countdown(3, sleep_fn=boom, print_fn=lambda *_: None)
        countdown(0, sleep_fn=boom)  # zero: no sleep, no error


if __name__ == "__main__":
    unittest.main()
