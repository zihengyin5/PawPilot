"""Bubu icon: embedded PNG, derived .ico, GUI + packaging wiring."""
import io
import pathlib
import os
import tempfile
import unittest

from pawpilot.icon import (
    ICO_SIZES, ensure_app_ico, icon_png_bytes, write_icon_ico,
    write_icon_png,
)


class TestEmbeddedIcon(unittest.TestCase):
    def test_png_is_256_square(self):
        from PIL import Image
        data = icon_png_bytes()
        self.assertTrue(data.startswith(b"\x89PNG"))
        image = Image.open(io.BytesIO(data))
        self.assertEqual(image.size, (256, 256))

    def test_write_png_and_ico(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            png = write_icon_png(os.path.join(tmp, "bubu.png"))
            self.assertEqual(pathlib.Path(png).read_bytes(), icon_png_bytes())
            ico = write_icon_ico(os.path.join(tmp, "app.ico"))
            self.assertTrue(pathlib.Path(ico).read_bytes()[:4].startswith(b"\x00\x00\x01\x00"))
            with Image.open(ico) as im:
                sizes = im.ico.sizes()
            self.assertIn((256, 256), sizes)
            self.assertIn((16, 16), sizes)
            self.assertTrue(set(ICO_SIZES) >= {(16, 16), (256, 256)})

    def test_ensure_app_ico_generates_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = ensure_app_ico(tmp)
            self.assertTrue(os.path.exists(path))
            stamp = os.path.getmtime(path)
            self.assertEqual(ensure_app_ico(tmp), path)
            self.assertEqual(os.path.getmtime(path), stamp)

    def test_build_command_uses_bubu_ico(self):
        import build_gui
        cmd = build_gui.build_command(python="python")
        self.assertIn("--icon", cmd)
        self.assertTrue(cmd[cmd.index("--icon") + 1].endswith("app.ico"))


try:
    from pawpilot.gui import QT_AVAILABLE
except Exception:  # pragma: no cover
    QT_AVAILABLE = False


@unittest.skipUnless(QT_AVAILABLE, "PySide6 not installed")
class TestGuiIcon(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_window_icon_is_bubu(self):
        from pawpilot.gui import MainWindow, bubu_icon
        self.assertFalse(bubu_icon().isNull())
        win = MainWindow()
        self.assertFalse(win.windowIcon().isNull())
        win.close()


if __name__ == "__main__":
    unittest.main()
