import ctypes as ct
import unittest
from unittest.mock import Mock, patch

from pawpilot import glass


class GlassTests(unittest.TestCase):
    def test_materials(self):
        self.assertEqual(glass.backdrop_type("acrylic"), 3)
        self.assertEqual(glass.backdrop_type("mica"), 2)

    def test_tint_byte_order(self):
        tint = glass.pack_argb(153, 16, 32, 48)
        self.assertEqual(tint, 0x99102030)
        self.assertEqual(glass.accent_tint(tint), 0x99302010)
        with self.assertRaises(ValueError):
            glass.pack_argb(256, 1, 2, 3)

    def test_mode(self):
        for override in (None, "auto", "native", "unknown"):
            for status in ("mica", "acrylic", "accent-acrylic"):
                self.assertEqual(glass.decide_mode("win32", override, status), "native")
                self.assertEqual(glass.decide_mode("linux", override, status), "painted")
            self.assertEqual(glass.decide_mode("win32", override, "unavailable: error"), "painted")
        self.assertEqual(glass.decide_mode("win32", " PAINTED ", "mica"), "painted")
        self.assertEqual(glass.decide_mode("darwin", "off", "unavailable"), "off")
        self.assertEqual(glass.decide_mode("win32", "off", "mica"), "off")

    def test_non_windows(self):
        with patch.object(glass.sys, "platform", "linux"):
            self.assertTrue(glass.apply_native_glass(1, dark=False).startswith("unavailable:"))

    def test_dwm(self):
        api = Mock()
        api.DwmExtendFrameIntoClientArea.return_value = 0
        api.DwmSetWindowAttribute.side_effect = lambda h, key, ptr, n: -1 if key == 34 else 0
        with patch.object(glass.sys, "platform", "win32"), \
                patch.object(ct, "WinDLL", create=True, return_value=api):
            self.assertEqual(glass.apply_native_glass(42, dark=True, backdrop="mica"), "mica")
        margins = api.DwmExtendFrameIntoClientArea.call_args.args[1]._obj
        self.assertEqual((margins.left, margins.right, margins.top, margins.bottom), (-1,) * 4)
        values = {key: data._obj.value for (hwnd, key, data, size), _ in
                  api.DwmSetWindowAttribute.call_args_list}
        self.assertEqual(values, {20: 1, 33: 2, 34: 0xFFFFFFFE, 38: 2})
        api.SetWindowCompositionAttribute.assert_not_called()

    def test_accent_fallback_and_failure(self):
        api = Mock()
        api.DwmExtendFrameIntoClientArea.return_value = 0
        api.DwmSetWindowAttribute.return_value = -1
        accent = api.SetWindowCompositionAttribute
        accent.return_value = 1
        with patch.object(glass.sys, "platform", "win32"), \
                patch.object(ct, "WinDLL", create=True, return_value=api):
            result = glass.apply_native_glass(42, dark=False, tint_argb=0x99123456)
            self.assertEqual(result, "accent-acrylic")
            data = accent.call_args.args[1]._obj
            policy = data.pvData.contents
            self.assertEqual((data.Attrib, data.cbData, policy.AccentState), (19, 16, 4))
            self.assertEqual(policy.GradientColor, 0x99563412)
            accent.return_value = 0
            self.assertTrue(glass.apply_native_glass(42, dark=True).startswith("unavailable:"))
            accent.side_effect = OSError("unsupported")
            self.assertTrue(glass.apply_native_glass(42, dark=True).startswith("unavailable:"))


class GlassWindowTests(unittest.TestCase):
    def test_equal_meters_and_log_at_default_and_minimum_size(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from pawpilot import gui
        if not gui.QT_AVAILABLE:
            self.skipTest("PySide6 not installed")

        app = gui.QApplication.instance() or gui.QApplication([])
        with patch.object(gui._StatsPoller, "poll"):
            window = gui.MainWindow()
            self.addCleanup(window.close)
            window.show()
            window._log("First\nSecond\nThird")
            for width, height, vram in [(960, 690, 8), (760, 590, 24), (760, 590, 128)]:
                window.resize(width, height)
                window._on_stats(dict(gpu=100, cpu=18, vram_used_gb=vram - 0.1,
                                      vram_total_gb=vram))
                app.processEvents()
                self.assertEqual((window.width(), window.height()), (width, height))
                widths = [bar.width() for bar in (window.gpu_bar, window.vram_bar, window.cpu_bar)]
                self.assertLessEqual(max(widths) - min(widths), 1)
                self.assertGreaterEqual(window.vram_label.width(), window.vram_label.sizeHint().width())
                self.assertEqual(window.log_view.verticalScrollBar().maximum(), 0)

    def test_transparent_native_root_and_painted_override(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from pawpilot import gui
        if not gui.QT_AVAILABLE:
            self.skipTest("PySide6 not installed")
        from pawpilot import glass_widgets

        app = gui.QApplication.instance() or gui.QApplication([])
        with patch.object(gui._StatsPoller, "poll"), \
                patch.object(glass_widgets, "sys", Mock(platform="win32")), \
                patch.object(glass_widgets, "apply_native_glass", return_value="acrylic") as api, \
                patch.dict(os.environ, PAWPILOT_GLASS="auto"):
            window = gui.MainWindow()
            self.addCleanup(window.close)
            window.show()
            app.processEvents()
            api.assert_called_once_with(int(window.winId()), dark=False)
            self.assertEqual(window.centralWidget().mode, "native")
            image = window.grab().toImage()
            self.assertEqual(image.pixelColor(1, 1).alpha(), 0)
            self.assertIn(image.pixelColor(image.width() // 3, image.height() // 5).alpha(),
                          range(70, 160))

            window.hide()
            os.environ["PAWPILOT_GLASS"] = "painted"
            window.show()
            app.processEvents()
            self.assertEqual(api.call_count, 1)
            self.assertEqual(window.centralWidget().mode, "painted")
            image = window.grab().toImage()
            self.assertEqual(image.pixelColor(1, 1).alpha(), 255)
            self.assertNotEqual(image.pixelColor(1, 1), image.pixelColor(image.width() - 2, 1))
