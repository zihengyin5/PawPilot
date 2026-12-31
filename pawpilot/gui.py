"""PySide6 desktop client.

A window over :class:`~pawpilot.agent.Agent`: goal input, one-click
quick tasks, model picker, confirmation options, start/stop, a live log,
a compact GPU/VRAM/CPU readout (real numbers, ``--`` when unavailable),
and a confirmation dialog (default: refuse) before risky actions. The
agent runs in a worker thread; stop takes effect at the next step
boundary. Screenshots are processed locally and never uploaded.

Pure helpers (config building, confirm gate, stats parsing) do not need
Qt, so they are unit-tested headless::

    pip install -r requirements-gui.txt
    python -m pawpilot --gui        # or: pawpilot-gui
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from functools import partial

from . import __version__
from .agent import Agent, AgentResult
from .apps import APPS
from .config import Config
from .executor import launch_app
from .i18n import LANGUAGES, load_language, save_language, t
from .icon import icon_png_bytes
from .intents import parse_intent
from .ollama_client import OllamaClient, OllamaError
from .quick_tasks import QUICK_TASKS as QUICK_KEYS, quick_tasks
from .safety import EmergencyStop, needs_confirmation
from .screen import capture

try:  # Qt is optional: the CLI must keep working without it.
    from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal
    from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPixmap
    from PySide6.QtWidgets import (
        QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel,
        QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
        QPushButton, QSpinBox, QVBoxLayout,
    )
    from .glass_widgets import GlassBackdrop, GlassCheckBox, GlassComboBox, line_icon, shadow
    QT_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only without PySide6
    QT_AVAILABLE = False

GOAL_EXAMPLES = tuple(t("example", lang) for lang in ("zh", "en", "ja"))
# Compatibility for callers displaying the old (label, example goal) pairs.
QUICK_TASKS = tuple((label, "打开" + label) for label, _ in quick_tasks("zh"))


def build_gui_config(model: str, confirm_mode: str = "risky",
                     dry_run: bool = False, max_steps: int = 50,
                     base: Config | None = None) -> Config:
    """Config from GUI fields, validated exactly like the CLI's."""
    cfg = base or Config.from_env()
    cfg.model = (model or "").strip()
    cfg.confirm_mode = confirm_mode
    cfg.dry_run = dry_run
    cfg.max_steps = int(max_steps)
    return cfg.validate()


def validate_goal(goal: str, lang="zh") -> str:
    goal = (goal or "").strip()
    if not goal:
        raise ValueError(t("empty_goal", lang))
    return goal


def format_result(result: AgentResult, lang="zh") -> str:
    text = t("result", lang, status=t(result.status, lang), n=result.steps_taken)
    if result.message and result.status != "done":
        text += f" — {result.message}"
    return text


# -- real system stats for the overlay (never invented) -------------------

def parse_nvidia_smi(text: str) -> dict | None:
    """Parse ``utilization.gpu, memory.used, memory.total`` CSV (MiB)."""
    for line in (text or "").strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 3:
            continue
        try:
            gpu, used, total = (float(p) for p in parts)
        except ValueError:
            continue
        if total <= 0:
            return None
        return {"gpu": gpu, "vram_used_gb": used / 1024,
                "vram_total_gb": total / 1024}
    return None


def cpu_percent(prev: tuple[float, float] | None,
                cur: tuple[float, float] | None) -> float | None:
    """Busy % between two (busy, total) counter samples."""
    if not prev or not cur:
        return None
    busy = cur[0] - prev[0]
    total = cur[1] - prev[1]
    if total <= 0:
        return None
    return max(0.0, min(100.0, 100.0 * busy / total))


def read_cpu_times() -> tuple[float, float] | None:
    """(busy, total) CPU counters: /proc/stat on Linux, GetSystemTimes
    on Windows. None anywhere else / on failure."""
    try:
        with open("/proc/stat", encoding="ascii") as fh:
            fields = [float(v) for v in fh.readline().split()[1:]]
        idle = fields[3] + (fields[4] if len(fields) > 4 else 0.0)
        total = sum(fields)
        return total - idle, total
    except (OSError, ValueError, IndexError):
        pass
    try:  # Windows
        import ctypes

        class _FileTime(ctypes.Structure):
            _fields_ = [("lo", ctypes.c_uint32), ("hi", ctypes.c_uint32)]

        idle, kernel, user = _FileTime(), _FileTime(), _FileTime()
        ok = ctypes.windll.kernel32.GetSystemTimes(  # type: ignore[attr-defined]
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        if not ok:
            return None

        def _ticks(ft) -> float:
            return float((ft.hi << 32) | ft.lo)

        total = _ticks(kernel) + _ticks(user)  # kernel includes idle
        return total - _ticks(idle), total
    except Exception:
        return None


def _no_window_kwargs() -> dict:
    """Windows: stop child console apps (nvidia-smi) flashing a black
    console window every poll, esp. when GUI runs under pythonw."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def collect_stats(prev_cpu=None) -> tuple[dict, tuple | None]:
    """One overlay sample. Missing sources stay None (-> '--')."""
    stats: dict = {"gpu": None, "vram_used_gb": None,
                   "vram_total_gb": None, "cpu": None}
    try:
        out = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, **_no_window_kwargs())
        parsed = parse_nvidia_smi(out.stdout)
        if parsed:
            stats.update(parsed)
    except (OSError, subprocess.SubprocessError):
        pass
    cur_cpu = read_cpu_times()
    stats["cpu"] = cpu_percent(prev_cpu, cur_cpu)
    return stats, cur_cpu


def format_overlay(stats: dict) -> dict:
    """Overlay label texts; unknown values render as '--'."""
    def pct(value):
        return "--" if value is None else f"{value:.0f}%"

    used, total = stats.get("vram_used_gb"), stats.get("vram_total_gb")
    vram = "--" if used is None or not total else f"{used:.1f}/{total:.0f}GB"
    return {"gpu": f"GPU {pct(stats.get('gpu'))}",
            "vram": f"VRAM {vram}",
            "cpu": f"CPU {pct(stats.get('cpu'))}"}



class ConfirmGate:
    """Thread-safe bridge between the agent worker and a confirm dialog.

    ``ask_fn(description)`` is called from the worker thread and must arrange
    for :meth:`resolve` to be called with the user's answer (in the GUI it
    emits a Qt signal; the dialog runs on the main thread). ``stop()``
    releases a pending question as "no" and makes later questions fail
    closed.
    """

    def __init__(self, ask_fn, lang="en"):
        self.lang = lang
        self.ask_fn = ask_fn
        self.stop_event = threading.Event()
        self._answered = threading.Event()
        self._answer = False
        self._lock = threading.Lock()

    def __call__(self, action, mode: str = "risky") -> bool:
        if not needs_confirmation(action, mode):
            return True
        if self.stop_event.is_set():
            return False
        with self._lock:
            self._answer = False
            self._answered.clear()
        self.ask_fn(action.confirmation_text(self.lang))
        while not self._answered.wait(0.1):
            if self.stop_event.is_set():
                return False
        return self._answer and not self.stop_event.is_set()

    def resolve(self, allowed: bool) -> None:
        with self._lock:
            self._answer = bool(allowed)
        self._answered.set()

    def stop(self) -> None:
        self.stop_event.set()
        self.resolve(False)

    @property
    def stopped(self) -> bool:
        return self.stop_event.is_set()

    def sleep(self, seconds: float) -> None:
        """Interruptible sleep_fn for the agent (countdown / settle)."""
        self.stop_event.wait(max(0.0, seconds))



if QT_AVAILABLE:
    class AgentWorker(QThread):
        """Runs one Agent goal off the UI thread."""

        log = Signal(str)
        confirm_requested = Signal(str)

        def __init__(self, goal: str, config: Config, parent=None):
            super().__init__(parent)
            self.goal = goal
            self.config = config
            self.gate = ConfirmGate(
                lambda desc: self.confirm_requested.emit(desc), config.lang)

        def request_stop(self) -> None:
            self.gate.stop()

        def resolve_confirm(self, allowed: bool) -> None:
            self.gate.resolve(allowed)

        def run(self) -> None:  # noqa: D102 - QThread entry point
            cfg = self.config
            if cfg.dry_run:
                self.log.emit(t("dry_notice", cfg.lang))
            elif cfg.confirm_mode == "never":
                self.log.emit(t("unsafe", cfg.lang))
            agent = Agent(
                cfg, planner=None, capture_fn=partial(capture, lang=cfg.lang),
                confirm_fn=self.gate, print_fn=self.log.emit,
                sleep_fn=self.gate.sleep, stop_check=lambda: self.gate.stopped,
            )
            try:
                result = agent.run(self.goal)
            except Exception as e:
                result = AgentResult("error", message=str(e))
            self.result = result


    class QuickWorker(QThread):
        """A button press authorizes just this one registry entry."""

        def __init__(self, key, dry_run, lang, parent=None):
            super().__init__(parent)
            self.key, self.dry_run, self.lang = key, dry_run, lang

        def request_stop(self):
            self.requestInterruption()

        def _check_stop(self):
            if self.isInterruptionRequested():
                raise EmergencyStop()

        def run(self):
            try:
                target = launch_app(self.key, dry_run=self.dry_run, lang=self.lang,
                                    check_stop=self._check_stop)
                message = target if self.dry_run else t(
                    "opened", self.lang, app=APPS[self.key].label(self.lang), target=target)
                result = AgentResult("done", 1, message=message)
            except EmergencyStop:
                result = AgentResult("emergency_stop")
            except Exception as e:
                result = AgentResult("error", message=str(e))
            self.result = result


    class _ModelLoader(QObject):
        """Fetches the Ollama model list off the UI thread."""

        loaded = Signal(object)   # list[str]
        failed = Signal(str)

        def __init__(self, ollama_url: str, lang: str):
            super().__init__()
            self.ollama_url = ollama_url
            self.lang = lang

        def start(self) -> None:
            threading.Thread(target=self._run, daemon=True).start()

        def _run(self) -> None:
            try:
                models = OllamaClient(self.ollama_url, lang=self.lang).list_models()
            except (OllamaError, ValueError) as e:
                self.failed.emit(str(e))
            else:
                self.loaded.emit(models)

    class _StatsPoller(QObject):
        """GPU/VRAM/CPU overlay samples off the UI thread."""

        sampled = Signal(object)  # stats dict

        def __init__(self):
            super().__init__()
            self._prev_cpu = None
            self._busy = False

        def poll(self) -> None:
            if self._busy:
                return
            self._busy = True
            threading.Thread(target=self._run, daemon=True).start()

        def _run(self) -> None:
            try:
                stats, self._prev_cpu = collect_stats(self._prev_cpu)
                if not QApplication.closingDown():
                    self.sampled.emit(stats)
            finally:
                self._busy = False


    _STYLE = """
    QWidget { font-family: "Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI",
              "Noto Sans", "Noto Sans CJK SC", sans-serif; font-size: 14px; color: #14294b; }
    QMainWindow, QWidget#root, QLabel, QCheckBox { background: transparent; }
    QDialog, QMessageBox, QMenu, QComboBox QAbstractItemView, QToolTip {
        background: #f6f9ff; color: #14294b; selection-background-color: #205cbb;
        selection-color: white; }
    QMenu::item:selected { background: #dce9ff; }
    QFrame#card, QFrame#header {
        background: rgba(255,255,255,113); border: 1px solid rgba(255,255,255,172);
        border-top-color: rgba(255,255,255,245); border-radius: 26px; }
    QFrame#header { background: rgba(255,255,255,97); }
    QLabel#muted { color: #435476; font-size: 13px; }
    QLabel#title { font-size: 23px; font-weight: 700; }
    QLabel#section { font-size: 18px; font-weight: 700; }
    QLabel#stats { color: #233e67; font-size: 13px; font-weight: 600; }
    QLabel#pill { background: rgba(216,255,244,163); color: #006451; font-size: 13px; font-weight: 600;
        border: 1px solid rgba(255,255,255,210); border-radius: 18px;
        min-height: 34px; min-width: 52px; padding: 0 8px; }
    QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QPushButton, QFrame#steps {
        background: rgba(255,255,255,121); border: 1px solid rgba(255,255,255,176);
        border-top-color: white; border-radius: 18px; padding: 0 12px; min-height: 36px;
        selection-background-color: #135dca; selection-color: white;
        placeholder-text-color: #566888; }
    QComboBox { padding: 0 30px 0 14px; }
    QComboBox::drop-down { border: none; background: transparent; width: 30px; }
    QComboBox::down-arrow { image: none; }
    QComboBox QLineEdit, QSpinBox QLineEdit, QSpinBox {
        background: transparent; border: none; min-height: 0; padding: 0; }
    QLineEdit#goal { font-size: 16px; padding: 0 19px; border-radius: 25px;
        min-height: 48px; background: rgba(255,255,255,148); }
    QPlainTextEdit { background: rgba(255,255,255,94); min-height: 74px;
        font-size: 14px; padding: 9px 15px; color: #273e64; }
    QPushButton { color: #193f78; border-radius: 19px; }
    QPushButton#quick { padding: 0 3px; min-height: 28px; border-radius: 15px; font-size: 13px; }
    QFrame#steps { padding: 0; }
    QPushButton#step { font-size: 19px; padding: 0; border-radius: 16px;
                        min-height: 0; border: none; background: transparent; }
    QPushButton:hover, QPushButton#step:hover, QComboBox:hover {
        background: rgba(255,255,255,203); color: #0053c2; }
    QPushButton:pressed, QPushButton#step:pressed { background: #c3dcff; }
    QPushButton:disabled { background: rgba(255,255,255,74); color: #687894; }
    QPushButton#start, QPushButton#stop { min-height: 42px; border-radius: 22px; font-size: 15px; }
    QPushButton#start { background: #1669e8; color: white; font-weight: 600;
        border: 1px solid rgba(39,101,220,135); border-top-color: #76acff; }
    QPushButton#start:hover { background: #0759cd; }
    QPushButton#start:pressed { background: #08469b; }
    QPushButton#start:disabled { background: rgba(216,229,248,140); color: #607491; border-color: white; }
    QPushButton#stop:enabled { color: #b21d33; background: #fff2f3; border-color: #ffb8c0; }
    QLineEdit#goal:focus, QComboBox:focus, QSpinBox:focus, QPushButton:focus,
    QPushButton#step:focus, QPushButton#start:focus { border: 1px solid #246ae1; }
    QCheckBox { spacing: 9px; }
    QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #98aace;
                            background: rgba(255,255,255,139); border-radius: 6px; }
    QCheckBox::indicator:checked { background: #196bea; border-color: #196bea; }
    QCheckBox::indicator:hover { border-color: #0571ec; }
    QProgressBar { background: rgba(47,73,132,37); border: none; border-radius: 3px; }
    QProgressBar::chunk { background: #2375e8; border-radius: 3px; }
    QScrollBar:vertical { width: 7px; background: transparent; }
    QScrollBar::handle:vertical { background: rgba(66,86,144,90); border-radius: 3px; min-height: 25px; }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
    """

    def bubu_icon() -> QIcon:
        """Window/taskbar icon: black-background Bubu (embedded PNG)."""
        pixmap = QPixmap()
        pixmap.loadFromData(icon_png_bytes(), "PNG")
        return QIcon(pixmap)

    _TASK_ICONS = {
        "bilibili": "M8 2l4 4 4-4 M3 6h18v14H3z M8 11v3 M16 11v3",
        "youtube": "M2 5h20v14H2z M10 9l5 3-5 3z",
        "github": "M6 6v12 M18 6v2q0 5-6 5t-6 3 M6 2a2 2 0 1 0 .1 0 M18 2a2 2 0 1 0 .1 0 M6 18a2 2 0 1 0 .1 0",
        "x": "M4 3h5l11 18h-5z M4 21l7-8 M14 10l6-7",
        "chatgpt": "M3 4h18v13H10l-5 4v-4H3z M8 9h8 M8 13h5",
        "wechat": "M10 15H7l-4 3 1-5a6 6 0 1 1 12-5 M12 11h10v8h-2v3l-4-3h-4z",
        "steam": "M2 13l7 3 4-7a4 4 0 1 1 4 4l-6 5a3 3 0 1 1-6-1",
        "vscode": "M3 6l5 5L18 3l3 2v14l-3 2L8 13l-5 5 M18 3v18",
        "notepad": "M5 3h14v18H5z M9 8h6 M9 12h6 M9 16h3",
        "calculator": "M4 2h16v20H4z M8 7h8 M8 12h1 M12 12h1 M16 12h.1 M8 17h1 M12 17h1 M16 17h.1",
        "explorer": "M2 5h7l2 3h11v12H2z M2 11h20",
        "settings": "M3 6h5m5 0h8M3 18h10m5 0h3 M8 6a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0 M13 18a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0",
    }

    class MainWindow(QMainWindow):
        def __init__(self, lang=None, dry_run=False):
            super().__init__()
            self.lang = lang or load_language()
            self._labels = {}
            self._status_key = "ready_hint"
            self._pill_key = "ready"
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setWindowTitle(f"PawPilot {__version__}")
            self.setWindowIcon(bubu_icon())
            self.resize(960, 690)
            self.setMinimumSize(760, 590)
            self.setStyleSheet(_STYLE)
            self.worker: AgentWorker | QuickWorker | None = None
            self._loader: _ModelLoader | None = None
            self._close_when_done = False
            self._running = False
            base = Config.from_env()

            self.language_combo = GlassComboBox()
            for code, label in LANGUAGES.items():
                self.language_combo.addItem(label, code)
            self.language_combo.setCurrentIndex(self.language_combo.findData(self.lang))
            self.language_combo.currentIndexChanged.connect(self._change_language)

            self.goal_edit = QLineEdit()
            self.goal_edit.setObjectName("goal")
            self.goal_edit.setMinimumHeight(48)
            self.goal_edit.returnPressed.connect(self._start)

            self.quick_buttons = []
            for key in QUICK_KEYS:
                btn = QPushButton()
                btn.setObjectName("quick")
                btn.setIcon(line_icon(_TASK_ICONS[key]))
                btn.clicked.connect(lambda _checked=False, k=key: self._quick_start(k))
                self.quick_buttons.append(btn)

            self.model_combo = GlassComboBox()
            self.model_combo.setEditable(True)
            self.model_combo.addItem(base.model)
            self.model_combo.setCurrentText(base.model)
            self.refresh_btn = QPushButton()
            self.refresh_btn.clicked.connect(self._refresh_models)

            self.confirm_combo = GlassComboBox()
            for mode in ("risky", "always", "never"):
                self.confirm_combo.addItem(t(mode, self.lang), mode)

            self.dry_run_check = GlassCheckBox()
            self.dry_run_check.setChecked(dry_run)
            self.minimize_check = GlassCheckBox()
            self.minimize_check.setChecked(True)
            self.steps_spin = QSpinBox()
            self.steps_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            self.steps_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.steps_spin.setRange(1, 500)
            self.steps_spin.setValue(50)

            self.start_btn = QPushButton()
            self.start_btn.setIcon(line_icon("M6 3l14 9L6 21z", "white"))
            self.start_btn.setObjectName("start")
            self.start_btn.setMinimumHeight(40)
            self.start_btn.clicked.connect(self._start)
            self.stop_btn = QPushButton()
            self.stop_btn.setIcon(line_icon("M5 5h14v14H5z", "#bf3448"))
            self.stop_btn.setEnabled(False)
            self.stop_btn.setObjectName("stop")
            self.stop_btn.clicked.connect(self._stop)

            self.status_label = QLabel()
            self.status_label.setObjectName("muted")
            self.log_view = QPlainTextEdit()
            self.log_view.setReadOnly(True)
            self.log_view.setMaximumBlockCount(1500)
            self.status_label.setTextFormat(Qt.TextFormat.PlainText)
            self.status_label.setWordWrap(False)
            self.status_label.setMinimumWidth(1)
            self.status_label.setMaximumHeight(48)
            self.status_pill = QLabel()
            self.status_pill.setObjectName("pill")
            self.status_pill.setAlignment(Qt.AlignCenter)
            self.status_pill.setFixedHeight(36)

            # Compact system readout (real numbers, -- when unavailable).
            self.gpu_label = QLabel("GPU --")
            self.vram_label = QLabel("VRAM --")
            self.cpu_label = QLabel("CPU --")
            self.gpu_bar = QProgressBar()
            self.vram_bar = QProgressBar()
            self.cpu_bar = QProgressBar()
            for label in (self.gpu_label, self.vram_label, self.cpu_label):
                label.setObjectName("stats")
            for bar in (self.gpu_bar, self.vram_bar, self.cpu_bar):
                bar.setRange(0, 100)
                bar.setValue(0)
                bar.setTextVisible(False)
                bar.setFixedHeight(6)
                # Reserve the same space for a two-digit VRAM reading in every group.
                bar.setMinimumWidth(105)

            title = QLabel("PawPilot")
            title.setObjectName("title")
            self.subtitle = QLabel()
            self.subtitle.setObjectName("muted")
            banner = QFrame()
            banner.setObjectName("header")
            header = QHBoxLayout(banner)
            header.setContentsMargins(14, 9, 14, 9)
            header.setSpacing(8)
            logo = QLabel()
            avatar = QPixmap(100, 100)
            avatar.fill(Qt.transparent)
            with QPainter(avatar) as painter:
                painter.setRenderHint(QPainter.Antialiasing)
                clip = QPainterPath()
                clip.addRoundedRect(0, 0, 100, 100, 28, 28)
                painter.setClipPath(clip)
                painter.drawPixmap(0, 0, self.windowIcon().pixmap(100, 100))
            avatar.setDevicePixelRatio(2)
            logo.setPixmap(avatar)
            header.addWidget(logo)
            branding = QVBoxLayout()
            branding.setSpacing(0)
            branding.addWidget(title)
            branding.addWidget(self.subtitle)
            header.addLayout(branding)
            header.addStretch(1)
            meters = QHBoxLayout()
            meters.setSpacing(10)
            for label, bar in ((self.gpu_label, self.gpu_bar),
                               (self.vram_label, self.vram_bar),
                               (self.cpu_label, self.cpu_bar)):
                meter = QVBoxLayout()
                meter.setSpacing(7)
                meter.addStretch()
                meter.addWidget(label)
                meter.addWidget(bar)
                meter.addStretch()
                meters.addLayout(meter, 1)
            header.addLayout(meters, 6)
            header.addStretch(1)
            header.addWidget(self.status_pill)

            def panel(caption, status=None):
                card = QFrame()
                card.setObjectName("card")
                shadow(card)
                layout = QVBoxLayout(card)
                layout.setContentsMargins(15, 10, 15, 12)
                layout.setSpacing(6)
                label = self._labels[caption] = QLabel()
                label.setObjectName("section")
                heading = QHBoxLayout()
                heading.addWidget(label)
                if status is not None:
                    heading.addStretch()
                    heading.addWidget(status)
                layout.addLayout(heading)
                return card, layout

            self.card, form = panel("goal")
            form.addStretch(1)
            form.addWidget(self.goal_edit)
            form.addStretch(1)
            self.quick_label = QLabel()
            self.quick_label.setObjectName("muted")
            form.addWidget(self.quick_label)
            grid = QGridLayout()
            grid.setSpacing(5)
            for i, button in enumerate(self.quick_buttons):
                grid.addWidget(button, i // 3, i % 3)
                grid.setColumnStretch(i % 3, 1)
            form.addLayout(grid)
            form.addStretch(1)
            row = QHBoxLayout()
            row.addWidget(self.start_btn, 2)
            row.addWidget(self.stop_btn, 1)
            form.addLayout(row)

            settings, options = panel("options", self.language_combo)
            options.addStretch(1)
            row = QHBoxLayout()
            row.addWidget(self.model_combo, 1)
            row.addWidget(self.refresh_btn)
            options.addLayout(row)
            options.addStretch(1)
            options.addWidget(self.confirm_combo)
            options.addStretch(1)
            row = QHBoxLayout()
            self.steps_label = QLabel()
            row.addWidget(self.steps_label)
            row.addStretch()
            stepper = QFrame()
            stepper.setObjectName("steps")
            segments = QHBoxLayout(stepper)
            segments.setContentsMargins(2, 1, 2, 1)
            segments.setSpacing(0)
            row.addWidget(stepper)
            self.step_buttons = []
            for symbol, name, change in (("−", "less", self.steps_spin.stepDown),
                                         ("+", "more", self.steps_spin.stepUp)):
                button = QPushButton(symbol)
                button.setAccessibleName(t(name, self.lang))
                button.setFixedSize(34, 34)
                button.setObjectName("step")
                button.setAutoRepeat(True)
                button.clicked.connect(change)
                self.step_buttons.append(button)
                segments.addWidget(button)
                if symbol == "−":
                    segments.addWidget(self.steps_spin)
            options.addLayout(row)
            options.addStretch(2)
            options.addWidget(self.dry_run_check)
            options.addStretch(1)
            options.addWidget(self.minimize_check)
            options.addStretch(1)
            columns = QHBoxLayout()
            columns.setSpacing(16)
            columns.addWidget(self.card, 3)
            columns.addWidget(settings, 2)
            log_card, log = panel("log", self.status_label)
            log.setContentsMargins(19, 8, 19, 10)
            log.addWidget(self.log_view, 1)
            root_layout = QVBoxLayout()
            root_layout.setContentsMargins(16, 12, 16, 12)
            root_layout.setSpacing(9)
            root_layout.addWidget(banner)
            root_layout.addLayout(columns, 2)
            root_layout.addWidget(log_card, 1)
            container = GlassBackdrop()
            container.setObjectName("root")
            container.setLayout(root_layout)
            self.setCentralWidget(container)
            self._retranslate()
            self.ensurePolished()
            # Let the log absorb extra space on tall displays.
            for panel_widget in (self.card, settings):
                panel_widget.setMaximumHeight(380)
            self.setMinimumSize(container.minimumSizeHint().expandedTo(self.minimumSize()))

            self._stats = _StatsPoller()
            self._stats.sampled.connect(self._on_stats)
            self._stats_timer = QTimer(self)
            self._stats_timer.timeout.connect(self._stats.poll)
            self._stats_timer.start(2000)
            self._stats.poll()

        def showEvent(self, event) -> None:
            super().showEvent(event)
            self.centralWidget().activate(int(self.winId()))

        def _on_stats(self, stats: dict) -> None:
            labels = format_overlay(stats)
            used, total = stats.get("vram_used_gb"), stats.get("vram_total_gb")
            updates = (
                (self.gpu_label, labels["gpu"]),
                (self.vram_label, labels["vram"]),
                (self.cpu_label, labels["cpu"]),
            )
            bars = (
                (self.gpu_bar, int(stats["gpu"] or 0)),
                (self.cpu_bar, int(stats["cpu"] or 0)),
                (self.vram_bar,
                 int(100 * used / total) if used and total else 0),
            )
            if all(w.text() == t for w, t in updates) and \
                    all(b.value() == v for b, v in bars):
                return  # nothing changed: no repaint, no flicker
            self.setUpdatesEnabled(False)
            try:
                # Three-digit VRAM capacities need narrower text at minimum width.
                # Use capacity rather than current usage so updates don't resize the group.
                stats_style = "font-size: 11px;" if total and total >= 100 else ""
                for widget, text in updates:
                    if widget.styleSheet() != stats_style:
                        widget.setStyleSheet(stats_style)
                    if widget.text() != text:
                        widget.setText(text)
                for bar, value in bars:
                    if bar.value() != value:
                        bar.setValue(value)
            finally:
                self.setUpdatesEnabled(True)

        def _log(self, text: str) -> None:
            self.log_view.appendPlainText(text)

        def _change_language(self, index):
            self.lang = self.language_combo.itemData(index)
            self._retranslate()
            try:
                save_language(self.lang)
            except OSError as error:
                self._log(f"{t('error', self.lang)} — {error}")

        def _retranslate(self):
            lang = self.lang
            for key, widget in self._labels.items():
                widget.setText(t(key, lang))
            for widget, key in (
                (self.quick_label, "quick"), (self.start_btn, "start"),
                (self.stop_btn, "stop"), (self.refresh_btn, "refresh"),
                (self.dry_run_check, "dry"), (self.minimize_check, "minimize"),
                (self.steps_label, "steps"), (self.status_pill, self._pill_key),
            ):
                widget.setText(t(key, lang))
            for widget, key in (
                (self.language_combo, "language"), (self.model_combo, "model"),
                (self.confirm_combo, "mode"), (self.steps_spin, "steps"),
                (self.step_buttons[0], "less"), (self.step_buttons[1], "more"),
                (self.goal_edit, "goal"), (self.log_view, "log"),
            ):
                widget.setAccessibleName(t(key, lang))
            self.subtitle.setText(f"{t('subtitle', lang)} · {__version__}")
            self.goal_edit.setPlaceholderText(t("example", lang))
            self.log_view.setPlaceholderText(t("log_hint", lang))
            for index in range(self.confirm_combo.count()):
                self.confirm_combo.setItemText(index, t(self.confirm_combo.itemData(index), lang))
            for btn, (label, _) in zip(self.quick_buttons, quick_tasks(lang)):
                btn.setText(label)
                btn.setToolTip(t("quick_tip", lang, app=label))
            self._status(self._status_key)

        def _status(self, key):
            self._status_key = key
            self.status_label.setText(t(key, self.lang, n=self.model_combo.count()))

        def _set_running(self, running: bool) -> None:
            self._running = running
            self.start_btn.setEnabled(not running)
            self.stop_btn.setEnabled(running)
            for widget in (self.goal_edit, self.model_combo, self.language_combo,
                           self.refresh_btn, self.confirm_combo,
                           self.dry_run_check, self.minimize_check, self.steps_spin,
                           *self.step_buttons, *self.quick_buttons):
                widget.setEnabled(not running)
            self._pill_key = "running" if running else "ready"
            self.status_pill.setText(t(self._pill_key, self.lang))

        def _refresh_models(self) -> None:
            self.refresh_btn.setEnabled(False)
            self._status("loading")
            self._loader = _ModelLoader(Config.from_env().ollama_url, self.lang)
            self._loader.loaded.connect(self._on_models_loaded)
            self._loader.failed.connect(self._on_models_failed)
            self._loader.start()

        def _on_models_loaded(self, models) -> None:
            current = self.model_combo.currentText().strip()
            self.model_combo.clear()
            self.model_combo.addItems(models)
            if current:
                self.model_combo.setCurrentText(current)
            self.refresh_btn.setEnabled(not self._running)
            self._status("models" if models else "no_models")
            self._log(self.status_label.text() + "  " + ", ".join(models))

        def _on_models_failed(self, message: str) -> None:
            self.refresh_btn.setEnabled(not self._running)
            self._status("offline")
            self._log(f"{t('error', self.lang)} — {message}")

        def _quick_start(self, key: str) -> None:
            if self._running or key not in QUICK_KEYS:
                return
            self.worker = QuickWorker(key, self.dry_run_check.isChecked(), self.lang, self)
            self._run_worker()

        def _run_worker(self):
            self._status("running_hint")
            self._set_running(True)
            self.worker.finished.connect(self._on_finished)
            self.worker.start()

        def _start(self) -> None:
            if self._running:
                return
            try:
                goal = validate_goal(self.goal_edit.text(), self.lang)
                base = Config.from_env()
                base.lang = self.lang
                model = self.model_combo.currentText()
                intent = parse_intent(goal)
                if intent and not intent.remainder:
                    model = base.model
                cfg = build_gui_config(
                    model,
                    self.confirm_combo.currentData(),
                    self.dry_run_check.isChecked(),
                    self.steps_spin.value(), base)
            except ValueError as e:
                QMessageBox.warning(self, "PawPilot", str(e))
                return
            if cfg.confirm_mode == "never" and not cfg.dry_run:
                if not self._ask(t("auto_title", self.lang), t("auto", self.lang), warning=True):
                    return
            self._log(f"{t('goal', self.lang)} — {goal}")
            self.worker = AgentWorker(goal, cfg, parent=self)
            self.worker.log.connect(self._log)
            self.worker.confirm_requested.connect(self._on_confirm)
            self._run_worker()
            if self.minimize_check.isChecked():
                self.showMinimized()

        def _stop(self) -> None:
            if self.worker is not None and self.worker.isRunning():
                self.worker.request_stop()
                self.stop_btn.setEnabled(False)
                self._status("stopping")
                self._log(t("stop_requested", self.lang))

        def _ask(self, title, message, warning=False):
            box = QMessageBox(self)
            box.setWindowTitle(title)
            box.setIcon(QMessageBox.Icon.Warning if warning else QMessageBox.Icon.Question)
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setText(message)
            allow = box.addButton(t("allow", self.lang), QMessageBox.ButtonRole.AcceptRole)
            deny = box.addButton(t("deny" if not warning else "cancel", self.lang),
                                 QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(deny)
            box.setEscapeButton(deny)
            box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            box.exec()
            return box.clickedButton() is allow

        def _on_confirm(self, description: str) -> None:
            worker = self.worker
            allowed = self._ask(t("confirm", self.lang), t("question", self.lang, action=description))
            if worker is self.worker and isinstance(worker, AgentWorker):
                worker.resolve_confirm(allowed)

        def _on_finished(self) -> None:
            result = self.worker.result
            if isinstance(self.worker, QuickWorker) and result.status == "done":
                self._log(result.message)
            else:
                self._log(format_result(result, self.lang))
            self._status(result.status)
            self._set_running(False)
            self._pill_key = result.status if result.status in ("done", "error") else "emergency_stop"
            self.status_pill.setText(t(self._pill_key, self.lang))
            self.worker.deleteLater()
            self.worker = None
            if self.isMinimized():
                self.showNormal()
                self.raise_()
                self.activateWindow()
            if self._close_when_done:
                self.close()

        def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming
            if self.worker is not None and self.worker.isRunning():
                if not self._ask("PawPilot", t("close", self.lang), warning=True):
                    event.ignore()
                    return
                if self.worker is not None:
                    self._close_when_done = True
                    self.worker.request_stop()
                    event.ignore()
                    return
            event.accept()


def main(argv=None, lang=None, dry_run=False) -> int:
    if not QT_AVAILABLE:
        print(t("need_qt", lang or load_language()) + "  pip install -r requirements-gui.txt",
              file=sys.stderr)
        return 1
    app = QApplication(list(argv) if argv is not None else sys.argv)
    app.setWindowIcon(bubu_icon())
    window = MainWindow(lang, dry_run)
    window.show()
    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
