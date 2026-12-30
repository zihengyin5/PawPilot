import unittest

from pawpilot.actions import ActionError, parse_action


class TestParseAction(unittest.TestCase):
    def test_click_normalized_to_pixels(self):
        a = parse_action({"type": "click", "x": 500, "y": 250})
        self.assertTrue(a.is_risky)
        self.assertEqual(a.to_pixels(1920, 1080), (960, 270))
        self.assertEqual(parse_action({"type": "click", "x": 0, "y": 0}).to_pixels(1920, 1080), (0, 0))
        self.assertEqual(
            parse_action({"type": "click", "x": 1000, "y": 1000}).to_pixels(1920, 1080),
            (1919, 1079))

    def test_rejects_out_of_range_and_unknown(self):
        for raw in ({"type": "click", "x": 1001, "y": 0},
                    {"type": "click", "x": -1, "y": 0},
                    {"type": "click"},
                    {"type": "rm_rf"},
                    {"type": "type", "text": ""},
                    {"type": "key", "text": "ctrl c"},
                    {"type": "scroll", "amount": 0},
                    "click",
                    None):
            with self.assertRaises(ActionError, msg=str(raw)):
                parse_action(raw)

    def test_type_key_hotkey_scroll_wait(self):
        self.assertEqual(parse_action({"type": "type", "text": "你好"}).text, "你好")
        self.assertEqual(parse_action({"type": "key", "text": "ENTER"}).text, "enter")
        self.assertEqual(parse_action({"type": "hotkey", "text": "Ctrl + C"}).text, "ctrl+c")
        self.assertEqual(parse_action({"type": "scroll", "amount": -999}).amount, -50)
        self.assertEqual(parse_action({"type": "wait", "seconds": 999}).seconds, 30.0)
        self.assertFalse(parse_action({"type": "wait", "seconds": 1}).is_risky)
        self.assertFalse(parse_action({"type": "scroll", "amount": 3}).is_risky)

    def test_describe(self):
        self.assertIn("click at (10, 20)",
                      parse_action({"type": "click", "x": 10, "y": 20}).describe())


if __name__ == "__main__":
    unittest.main()
