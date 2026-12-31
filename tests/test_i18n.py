import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from string import Formatter
from unittest.mock import patch

from pawpilot.actions import Action
from pawpilot.cli import build_parser, config_from_args, main
from pawpilot.i18n import LANGUAGES, STRINGS, detect_language, load_language, save_language, t
from pawpilot.quick_tasks import quick_tasks


class LanguageTests(unittest.TestCase):
    def test_complete_tables_and_fallbacks(self):
        def fields(text):
            return {field for _, field, _, _ in Formatter().parse(text) if field}

        for lang in LANGUAGES:
            self.assertEqual(STRINGS[lang].keys(), STRINGS["en"].keys())
            for key, value in STRINGS[lang].items():
                self.assertTrue(value)
                self.assertEqual(fields(value), fields(STRINGS["en"][key]))
        self.assertEqual(t("start", "zz"), "Start")
        self.assertEqual(t("unknown", "zh"), "unknown")

    def test_env_precedence_and_locale(self):
        self.assertEqual(detect_language({"LC_ALL": "ja_JP.UTF-8", "LANG": "zh_CN"}), "ja")
        self.assertEqual(detect_language({"PAWPILOT_LANG": "zh", "LANG": "en_US"}), "zh")
        self.assertEqual(detect_language({}, "ja-JP"), "ja")
        self.assertEqual(detect_language({}, "de_DE"), "en")

    def test_preference_is_persistent_and_recovers_from_corruption(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp, patch.dict(os.environ, PAWPILOT_LANG="en"):
            path = Path(tmp) / "prefs" / "language.json"
            self.assertEqual(load_language(path), "en")
            save_language("ja", path)
            self.assertEqual(load_language(path), "ja")
            with self.assertRaises(ValueError):
                save_language("other", path)
            self.assertEqual(load_language(path), "ja")
            for invalid in ("{", "[]", '"other"'):
                path.write_text(invalid)
                self.assertEqual(load_language(path), "en")

    def test_cli_lang_including_help(self):
        for lang in LANGUAGES:
            cfg = config_from_args(build_parser().parse_args(["--lang", lang, "open github"]))
            self.assertEqual(cfg.lang, lang)
            with redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as exit:
                main(["--help", "--lang", lang])
            self.assertEqual(exit.exception.code, 0)
            self.assertIn(t("verify", lang), out.getvalue())

    def test_translated_approval_preserves_entire_payload(self):
        payload = "猫" * 110 + "<end>"
        for lang in LANGUAGES:
            description = Action("type", text=payload).confirmation_text(lang)
            self.assertIn(payload, description)
            self.assertIn(t("type", lang), description)

    def test_same_quick_task_ids_in_every_language(self):
        labels = []
        for lang in LANGUAGES:
            items = quick_tasks(lang)
            self.assertEqual(len(items), 12)
            self.assertEqual([key for _, key in items], [
                "bilibili", "youtube", "github", "x", "chatgpt", "wechat", "steam",
                "vscode", "notepad", "calculator", "explorer", "settings"])
            labels.append(items[8][0])
        self.assertEqual(labels, ["Notepad", "记事本", "メモ帳"])
