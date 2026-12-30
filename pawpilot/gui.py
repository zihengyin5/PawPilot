"""PySide6 GUI client, styled after the PawPilot demo video.

Look & flow (demo: dark navy-purple desktop, left dock, central window,
mint paw cursor, GPU/VRAM/CPU overlay, "Thinking locally..." status,
typing text):

- deep navy-purple gradient "desktop" with a left dock (paw logo that
  pulses while the agent thinks, shortcuts for goal / run / stop /
  models / log);
- a central rounded window card holding the goal input (its placeholder
  types itself through examples), model picker, options, start/stop,
  a typewriter activity line and the live log;
- a mint paw cursor that floats around the card with a sparkle trail
  (faster while running) — purely decorative, click-through;
- a top-right overlay with *real* GPU / VRAM / CPU numbers
  (``nvidia-smi`` + OS CPU counters; ``--`` when unavailable, never
  invented);
- a status pill: "Ready — local only" -> "Thinking locally..." with
  animated dots while a run is in flight.

Functionally it is the same thin shell over
:class:`~pawpilot.agent.Agent` as before: the agent runs in a worker
thread, its ``print_fn`` becomes log lines, its ``confirm_fn`` blocks
the worker until the user answers the confirmation dialog on the main
thread, and stop takes effect at the next step boundary.

Pure helpers (config building, confirm gate, stats parsing, the typing
cycle) do not need Qt, so they are unit-tested headless. Qt classes are
only defined when PySide6 is installed::

    pip install -r requirements-gui.txt
    python -m pawpilot --gui        # or: pawpilot-gui
"""
from __future__ import annotations

import math
import subprocess
import sys
import threading

from . import __version__
from .agent import Agent, AgentResult
from .config import CONFIRM_MODES, Config
from .executor import make_executor
from .ollama_client import OllamaClient, OllamaError
from .planner import Planner
from .safety import needs_confirmation
from .screen import capture

try:  # Qt is optional: the CLI must keep working without it.
    from PySide6.QtCore import QObject, QPointF, QRectF, QThread, QTimer, Qt, Signal
    from PySide6.QtGui import QColor, QPainter, QPen
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel,
        QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
        QPushButton, QSpinBox, QVBoxLayout, QWidget,
    )
    QT_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only without PySide6
    QT_AVAILABLE = False

# (mode, label) pairs for the confirmation-mode picker, safest first.
CONFIRM_MODE_OPTIONS = (
    ("risky", "危险动作先确认（推荐）"),
    ("always", "每一步都确认"),
    ("never", "不确认，直接执行（危险）"),
)

STATUS_LABELS = {
    "done": "✅ 完成",
    "stopped_by_user": "⛔ 已拒绝该动作，停止",
    "emergency_stop": "🛑 已停止",
    "max_steps": "⏹️ 达到最大步数",
    "planner_failed": "⚠️ 模型输出无法解析",
    "stuck": "🚫 卡住了，已停止乱点",
    "error": "❌ 出错",
}

# Demo palette: deep navy-purple desktop, mint paw, violet accents.
COLORS = {
    "bg_deep": "#0b1026",
    "bg_mid": "#1b1035",
    "bg_violet": "#2a1450",
    "card": "rgba(22, 26, 52, 235)",
    "dock": "rgba(16, 18, 40, 220)",
    "border": "#3b2d6b",
    "mint": "#5eead4",
    "violet": "#8b5cf6",
    "text": "#e6e9ff",
    "muted": "#9aa3c7",
}

GOAL_EXAMPLES = (
    "打开记事本，写一句 hello pawpilot",
    "打开计算器，算 128 × 46",
    "打开浏览器，搜索本地 AI",
    "打开文件资源管理器",
    "open notepad and type hello pawpilot",
)

# One-click common tasks: (button label, goal). Clicking a button fills
# the goal box and starts immediately — no typing, no second click.
QUICK_TASKS = (
    ("📝 记事本写字", "打开记事本，写一句 hello pawpilot"),
    ("🧮 计算器", "打开计算器，算 128 × 46"),
    ("🌐 浏览器搜索", "打开浏览器，搜索本地 AI"),
    ("📁 文件管理", "打开文件资源管理器"),
    ("🎨 画图", "打开画图"),
    ("⚙️ 系统设置", "打开设置"),
)


def build_gui_config(model: str, confirm_mode: str = "risky",
                     dry_run: bool = False, max_steps: int = 50,
                     base: Config | None = None) -> Config:
    """Config from GUI fields, validated exactly like the CLI's."""
    if confirm_mode not in CONFIRM_MODES:
        raise ValueError(f"confirm_mode must be one of {CONFIRM_MODES}")
    cfg = base or Config.from_env()
    cfg.model = (model or "").strip()
    cfg.confirm_mode = confirm_mode
    cfg.dry_run = dry_run
    cfg.max_steps = int(max_steps)
    return cfg.validate()


def validate_goal(goal: str) -> str:
    goal = (goal or "").strip()
    if not goal:
        raise ValueError("先输入目标，或点上面的快捷任务，例如：打开记事本，写一句 hello")
    return goal


def format_result(result: AgentResult) -> str:
    label = STATUS_LABELS.get(result.status, result.status)
    text = f"{label}（{result.steps_taken} 步）"
    if result.message and result.status != "done":
        text += f"：{result.message}"
    return text


class TypingCycle:
    """Typewriter over example strings: type, hold, delete, next.

    One :meth:`step` per timer tick; deterministic so it is testable
    without Qt. ``hold``/``gap`` are in ticks.
    """

    def __init__(self, examples=GOAL_EXAMPLES, hold: int = 22, gap: int = 6):
        self.examples = tuple(examples) or ("",)
        self.hold = hold
        self.gap = gap
        self._index = 0
        self._chars = 0
        self._phase = "typing"  # typing -> holding -> deleting -> gap
        self._wait = 0

    @property
    def text(self) -> str:
        return self.examples[self._index][:self._chars]

    def step(self) -> str:
        current = self.examples[self._index]
        if self._phase == "typing":
            self._chars += 1
            if self._chars >= len(current):
                self._phase, self._wait = "holding", self.hold
        elif self._phase == "holding":
            self._wait -= 1
            if self._wait <= 0:
                self._phase = "deleting"
        elif self._phase == "deleting":
            self._chars = max(0, self._chars - 2)
            if self._chars == 0:
                self._phase, self._wait = "gap", self.gap
        else:  # gap
            self._wait -= 1
            if self._wait <= 0:
                self._index = (self._index + 1) % len(self.examples)
                self._phase = "typing"
        return self.text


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


def collect_stats(prev_cpu=None) -> tuple[dict, tuple | None]:
    """One overlay sample. Missing sources stay None (-> '--')."""
    stats: dict = {"gpu": None, "vram_used_gb": None,
                   "vram_total_gb": None, "cpu": None}
    try:
        out = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3)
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

    def __init__(self, ask_fn):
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
        self.ask_fn(action.describe())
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

    _STYLE = """
    QMainWindow, QWidget#desktop {
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
            stop:0 #0b1026, stop:0.55 #1b1035, stop:1 #2a1450);
        color: #e6e9ff;
        font-family: "Segoe UI", "Microsoft YaHei", sans-serif;
        font-size: 13px;
    }
    QFrame#dock {
        background: rgba(16, 18, 40, 220);
        border: 1px solid #3b2d6b; border-radius: 18px;
    }
    QFrame#card, QFrame#overlay {
        background: rgba(22, 26, 52, 235);
        border: 1px solid #3b2d6b; border-radius: 18px;
    }
    QLabel { color: #e6e9ff; background: transparent; }
    QLabel#muted, QLabel#activity { color: #9aa3c7; }
    QLabel#pill {
        background: rgba(94, 234, 212, 28); color: #5eead4;
        border: 1px solid rgba(94, 234, 212, 120);
        border-radius: 11px; padding: 3px 12px; font-weight: 600;
    }
    QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
        background: rgba(11, 16, 38, 200); color: #e6e9ff;
        border: 1px solid #3b2d6b; border-radius: 10px; padding: 6px 10px;
        selection-background-color: #8b5cf6;
    }
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
        border: 1px solid #5eead4;
    }
    QComboBox QAbstractItemView {
        background: #141a38; color: #e6e9ff;
        selection-background-color: #8b5cf6;
    }
    QPushButton {
        background: rgba(59, 45, 107, 160); color: #e6e9ff;
        border: 1px solid #3b2d6b; border-radius: 10px; padding: 7px 14px;
    }
    QPushButton:hover { border: 1px solid #5eead4; }
    QPushButton:disabled { color: #5b6285; }
    QPushButton#start {
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 #0d9488, stop:1 #8b5cf6);
        color: white; font-weight: 700; border: none;
    }
    QPushButton#start:disabled {
        background: rgba(59, 45, 107, 120); color: #5b6285;
    }
    QPushButton#quick {
        background: rgba(94, 234, 212, 26); border: 1px solid rgba(94, 234, 212, 90);
        border-radius: 12px; padding: 10px 6px; font-size: 13px; font-weight: 600;
    }
    QPushButton#quick:hover { background: rgba(94, 234, 212, 55); }
    QPushButton#quick:disabled { color: #5b6285; border-color: #3b2d6b; }
    QPushButton#dockbtn {
        background: rgba(59, 45, 107, 90); border-radius: 14px;
        font-size: 17px; padding: 8px 0;
    }
    QCheckBox { color: #c9cffb; background: transparent; spacing: 6px; }
    QProgressBar {
        background: rgba(11, 16, 38, 200); border: none;
        border-radius: 4px; height: 7px; text-align: center;
    }
    QProgressBar::chunk {
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 #5eead4, stop:1 #8b5cf6);
        border-radius: 4px;
    }
    """

    def _draw_paw(painter: QPainter, center: QPointF, size: float,
                  color: QColor) -> None:
        """Mint paw: one pad + four toes, soft glow underneath."""
        painter.setPen(Qt.PenStyle.NoPen)
        glow = QColor(color)
        glow.setAlpha(60)
        painter.setBrush(glow)
        painter.drawEllipse(center, size * 0.95, size * 0.95)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(center.x(), center.y() + size * 0.22),
                            size * 0.52, size * 0.42)  # main pad
        for dx, dy, r in ((-0.62, -0.28, 0.20), (-0.22, -0.52, 0.23),
                          (0.22, -0.52, 0.23), (0.62, -0.28, 0.20)):
            painter.drawEllipse(
                QPointF(center.x() + dx * size, center.y() + dy * size),
                r * size, r * size * 1.25)

    class PawBadge(QWidget):
        """Dock logo: mint paw that pulses while the agent thinks."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setFixedSize(52, 52)
            self._phase = 0.0
            self.pulsing = False
            timer = QTimer(self)
            timer.timeout.connect(self._tick)
            timer.start(50)

        def _tick(self) -> None:
            self._phase += 0.35 if self.pulsing else 0.08
            self.update()

        def paintEvent(self, _event) -> None:  # noqa: N802
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            scale = 1.0 + 0.10 * math.sin(self._phase)
            _draw_paw(painter, QPointF(26, 26), 17 * scale,
                      QColor(COLORS["mint"]))

    class PawCursor(QWidget):
        """Decorative paw cursor floating over the card (click-through),
        with a fading sparkle trail — the demo's mint paw."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
            self._t = 0.0
            self.speed = 1.0
            self._trail: list[tuple[QPointF, float]] = []
            timer = QTimer(self)
            timer.timeout.connect(self._tick)
            timer.start(33)

        def _pos(self) -> QPointF:
            w, h = max(self.width(), 1), max(self.height(), 1)
            x = w * (0.64 + 0.20 * math.sin(self._t * 0.7))
            y = h * (0.55 + 0.34 * math.sin(self._t * 1.13 + 1.2))
            return QPointF(x, y)

        def _tick(self) -> None:
            self._t += 0.016 * self.speed
            self._trail.append((self._pos(), 1.0))
            self._trail = [(p, a - 0.06) for p, a in self._trail[-14:]
                           if a > 0.06]
            self.update()

        def paintEvent(self, _event) -> None:  # noqa: N802
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            mint = QColor(COLORS["mint"])
            for point, alpha in self._trail:  # sparkles
                sparkle = QColor(mint)
                sparkle.setAlpha(int(120 * alpha))
                painter.setPen(QPen(sparkle, 1.4))
                r = 4.5 * alpha
                painter.drawLine(QPointF(point.x() - r, point.y()),
                                 QPointF(point.x() + r, point.y()))
                painter.drawLine(QPointF(point.x(), point.y() - r),
                                 QPointF(point.x(), point.y() + r))
            scale = 1.0 + 0.08 * math.sin(self._t * 4)
            _draw_paw(painter, self._pos(), 15 * scale, mint)

    class AgentWorker(QThread):
        """Runs one Agent goal off the UI thread."""

        log = Signal(str)
        confirm_requested = Signal(str)
        finished_result = Signal(object)  # AgentResult

        def __init__(self, goal: str, config: Config, parent=None):
            super().__init__(parent)
            self.goal = goal
            self.config = config
            self.gate = ConfirmGate(
                lambda desc: self.confirm_requested.emit(desc))

        def request_stop(self) -> None:
            self.gate.stop()

        def resolve_confirm(self, allowed: bool) -> None:
            self.gate.resolve(allowed)

        def run(self) -> None:  # noqa: D102 - QThread entry point
            cfg = self.config
            client = OllamaClient(cfg.ollama_url, timeout=cfg.timeout)
            try:
                installed = client.check(cfg.model)
            except OllamaError as e:
                self.log.emit(f"❌ {e}")
                self.finished_result.emit(
                    AgentResult("error", 0, [], str(e)))
                return
            self.log.emit(
                f"🐾 PawPilot {__version__} | model {cfg.model} | "
                f"Ollama {cfg.ollama_url} ({len(installed)} model(s) installed)")
            if cfg.dry_run:
                self.log.emit("🧪 Dry-run：只规划不操作鼠标键盘。")
            elif cfg.confirm_mode == "never":
                self.log.emit("⚠️ 不确认模式：动作直接执行，"
                              "把鼠标甩到屏幕角落可急停。")
            agent = Agent(
                cfg,
                planner=Planner(client, cfg.model, grid=cfg.grid),
                capture_fn=capture,
                executor_factory=lambda w, h: make_executor(cfg.dry_run, w, h),
                confirm_fn=self.gate,
                print_fn=self.log.emit,
                sleep_fn=self.gate.sleep,
                stop_check=lambda: self.gate.stopped,
            )
            try:
                result = agent.run(self.goal)
            except Exception as e:  # capture unavailable, executor failure...
                self.log.emit(f"❌ {e}")
                result = AgentResult("error", 0, [], str(e))
            self.finished_result.emit(result)

    class _ModelLoader(QObject):
        """Fetches the Ollama model list off the UI thread."""

        loaded = Signal(object)   # list[str]
        failed = Signal(str)

        def __init__(self, ollama_url: str):
            super().__init__()
            self.ollama_url = ollama_url

        def start(self) -> None:
            threading.Thread(target=self._run, daemon=True).start()

        def _run(self) -> None:
            try:
                models = OllamaClient(self.ollama_url).list_models()
            except OllamaError as e:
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
                self.sampled.emit(stats)
            finally:
                self._busy = False

    class MainWindow(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle(f"🐾 PawPilot {__version__}")
            self.resize(980, 640)
            self.setMinimumSize(820, 540)
            self.setStyleSheet(_STYLE)
            self.worker: AgentWorker | None = None
            self._loader: _ModelLoader | None = None
            self._close_when_done = False
            self._running = False
            base = Config.from_env()

            # -- controls (same as before, restyled) ----------------------
            self.goal_edit = QLineEdit()
            self.goal_edit.setPlaceholderText(
                "输入中文目标，例如：打开记事本，写一句 hello（回车开始）")
            self.goal_edit.setMinimumHeight(40)
            self.goal_edit.returnPressed.connect(self._start)

            # One-click quick tasks: click = fill + start.
            self.quick_buttons = []
            for label, goal in QUICK_TASKS:
                btn = QPushButton(label)
                btn.setObjectName("quick")
                btn.setToolTip(f"一键开始：{goal}")
                btn.clicked.connect(
                    lambda _checked=False, g=goal: self._quick_start(g))
                self.quick_buttons.append(btn)

            self.model_combo = QComboBox()
            self.model_combo.setEditable(True)
            self.model_combo.addItem(base.model)
            self.model_combo.setCurrentText(base.model)
            self.refresh_btn = QPushButton("刷新模型")
            self.refresh_btn.clicked.connect(self._refresh_models)

            self.confirm_combo = QComboBox()
            for mode, label in CONFIRM_MODE_OPTIONS:
                self.confirm_combo.addItem(label, mode)

            self.dry_run_check = QCheckBox("Dry-run（只规划，不真操作）")
            self.minimize_check = QCheckBox("开始后最小化窗口（确认弹窗仍会弹出）")
            self.minimize_check.setChecked(True)
            self.steps_spin = QSpinBox()
            self.steps_spin.setRange(1, 500)
            self.steps_spin.setValue(50)

            self.start_btn = QPushButton("▶ 一键开始")
            self.start_btn.setObjectName("start")
            self.start_btn.setMinimumHeight(44)
            self.start_btn.clicked.connect(self._start)
            self.stop_btn = QPushButton("⏹ 停止")
            self.stop_btn.setEnabled(False)
            self.stop_btn.clicked.connect(self._stop)

            self.status_label = QLabel("就绪。截图只在本机处理，不上传。")
            self.status_label.setObjectName("muted")
            self.activity_label = QLabel("🐾 Screenshots never leave your PC.")
            self.activity_label.setObjectName("activity")
            self.log_view = QPlainTextEdit()
            self.log_view.setReadOnly(True)
            self.log_view.setPlaceholderText("日志…")

            self.status_pill = QLabel("● Ready — local only")
            self.status_pill.setObjectName("pill")

            # -- left dock -------------------------------------------------
            self.paw_badge = PawBadge()
            dock_layout = QVBoxLayout()
            dock_layout.setContentsMargins(10, 14, 10, 14)
            dock_layout.setSpacing(10)
            dock_layout.addWidget(self.paw_badge,
                                  alignment=Qt.AlignmentFlag.AlignHCenter)
            self.dock_buttons = {}
            for key, icon, tip, slot in (
                    ("goal", "🎯", "输入目标", self._focus_goal),
                    ("run", "▶", "开始", self._start),
                    ("stop", "⏹", "停止", self._stop),
                    ("models", "⟳", "刷新模型", self._refresh_models),
                    ("log", "📋", "日志", self._focus_log)):
                btn = QPushButton(icon)
                btn.setObjectName("dockbtn")
                btn.setToolTip(tip)
                btn.clicked.connect(slot)
                dock_layout.addWidget(btn)
                self.dock_buttons[key] = btn
            self.dock_buttons["stop"].setEnabled(False)
            dock_layout.addStretch(1)
            dock = QFrame()
            dock.setObjectName("dock")
            dock.setFixedWidth(76)
            dock.setLayout(dock_layout)
            self.dock = dock

            # -- GPU/VRAM/CPU overlay (top-right, real numbers) -----------
            self.gpu_label = QLabel("GPU --")
            self.vram_label = QLabel("VRAM --")
            self.cpu_label = QLabel("CPU --")
            self.gpu_bar = QProgressBar()
            self.vram_bar = QProgressBar()
            self.cpu_bar = QProgressBar()
            for bar in (self.gpu_bar, self.vram_bar, self.cpu_bar):
                bar.setRange(0, 100)
                bar.setValue(0)
                bar.setTextVisible(False)
            overlay_layout = QVBoxLayout()
            overlay_layout.setContentsMargins(14, 10, 14, 10)
            overlay_layout.setSpacing(4)
            for label, bar in ((self.gpu_label, self.gpu_bar),
                               (self.vram_label, self.vram_bar),
                               (self.cpu_label, self.cpu_bar)):
                overlay_layout.addWidget(label)
                overlay_layout.addWidget(bar)
            overlay = QFrame()
            overlay.setObjectName("overlay")
            overlay.setFixedWidth(216)
            overlay.setLayout(overlay_layout)
            self.overlay = overlay

            # -- central window card ---------------------------------------
            title = QLabel(f"🐾 PawPilot {__version__}")
            title.setStyleSheet("font-size:17px; font-weight:700;")
            subtitle = QLabel("Local AI controls your desktop.")
            subtitle.setObjectName("muted")
            dots = QLabel('<span style="color:#f87171">●</span> '
                          '<span style="color:#fbbf24">●</span> '
                          '<span style="color:#5eead4">●</span>')
            header = QHBoxLayout()
            header.addWidget(dots)
            header.addSpacing(8)
            header.addWidget(title)
            header.addWidget(subtitle)
            header.addStretch(1)
            header.addWidget(self.status_pill)

            form = QVBoxLayout()
            form.setContentsMargins(20, 16, 20, 16)
            form.setSpacing(10)
            form.addLayout(header)
            form.addWidget(QLabel("想让我做什么？点快捷任务直接开始，或自己输入："))
            form.addWidget(self.goal_edit)
            for i in range(0, len(self.quick_buttons), 3):
                row = QHBoxLayout()
                for btn in self.quick_buttons[i:i + 3]:
                    row.addWidget(btn, 1)
                form.addLayout(row)
            row = QHBoxLayout()
            row.addWidget(QLabel("模型"))
            row.addWidget(self.model_combo, 1)
            row.addWidget(self.refresh_btn)
            form.addLayout(row)
            row = QHBoxLayout()
            row.addWidget(QLabel("确认模式"))
            row.addWidget(self.confirm_combo, 1)
            row.addWidget(QLabel("最大步数"))
            row.addWidget(self.steps_spin)
            form.addLayout(row)
            row = QHBoxLayout()
            row.addWidget(self.dry_run_check)
            row.addWidget(self.minimize_check)
            row.addStretch(1)
            form.addLayout(row)
            row = QHBoxLayout()
            row.addWidget(self.start_btn, 1)
            row.addWidget(self.stop_btn, 1)
            form.addLayout(row)
            form.addWidget(self.activity_label)
            form.addWidget(self.status_label)
            form.addWidget(self.log_view, 1)
            card = QFrame()
            card.setObjectName("card")
            card.setLayout(form)
            self.card = card

            right = QVBoxLayout()
            right.setSpacing(12)
            top = QHBoxLayout()
            top.addStretch(1)
            top.addWidget(overlay)
            right.addLayout(top)
            right.addWidget(card, 1)

            root_layout = QHBoxLayout()
            root_layout.setContentsMargins(16, 16, 16, 16)
            root_layout.setSpacing(14)
            root_layout.addWidget(dock)
            root_layout.addLayout(right, 1)
            container = QWidget()
            container.setObjectName("desktop")
            container.setLayout(root_layout)
            self.setCentralWidget(container)

            # Mint paw cursor floating over everything (click-through).
            self.paw_cursor = PawCursor(container)
            self.paw_cursor.setGeometry(container.rect())
            self.paw_cursor.raise_()

            # -- animation timers ------------------------------------------
            self._typing = TypingCycle()
            self._typing_timer = QTimer(self)
            self._typing_timer.timeout.connect(self._tick_placeholder)
            self._typing_timer.start(65)

            self._activity_target = ""
            self._activity_shown = 0
            self._activity_timer = QTimer(self)
            self._activity_timer.timeout.connect(self._tick_activity)
            self._activity_timer.start(18)

            self._dots = 0
            self._dots_timer = QTimer(self)
            self._dots_timer.timeout.connect(self._tick_dots)
            self._dots_timer.start(420)

            self._stats = _StatsPoller()
            self._stats.sampled.connect(self._on_stats)
            self._stats_timer = QTimer(self)
            self._stats_timer.timeout.connect(self._stats.poll)
            self._stats_timer.start(2000)
            self._stats.poll()

        # -- layout / animation -------------------------------------------
        def resizeEvent(self, event) -> None:  # noqa: N802
            super().resizeEvent(event)
            container = self.centralWidget()
            if container is not None and hasattr(self, "paw_cursor"):
                self.paw_cursor.setGeometry(container.rect())
                self.paw_cursor.raise_()

        def _tick_placeholder(self) -> None:
            if self._running or self.goal_edit.text():
                return
            self.goal_edit.setPlaceholderText(
                "目标，例如：" + self._typing.step() + "▌")

        def _tick_activity(self) -> None:
            if self._activity_shown < len(self._activity_target):
                self._activity_shown += 2
                self.activity_label.setText(
                    self._activity_target[:self._activity_shown] + "▌")
            elif self._activity_target:
                self.activity_label.setText(self._activity_target)

        def _tick_dots(self) -> None:
            if self._running:
                self._dots = (self._dots + 1) % 4
                self.status_pill.setText(
                    "🐾 Thinking locally" + "." * self._dots)

        def _set_activity(self, text: str) -> None:
            self._activity_target = text[:110]
            self._activity_shown = 0

        def _on_stats(self, stats: dict) -> None:
            labels = format_overlay(stats)
            self.gpu_label.setText(labels["gpu"])
            self.vram_label.setText(labels["vram"])
            self.cpu_label.setText(labels["cpu"])
            self.gpu_bar.setValue(int(stats["gpu"] or 0))
            self.cpu_bar.setValue(int(stats["cpu"] or 0))
            used, total = stats.get("vram_used_gb"), stats.get("vram_total_gb")
            self.vram_bar.setValue(
                int(100 * used / total) if used and total else 0)

        def _focus_goal(self) -> None:
            self.goal_edit.setFocus()
            self.goal_edit.selectAll()

        def _focus_log(self) -> None:
            self.log_view.setFocus()

        # -- helpers -----------------------------------------------------
        def _log(self, text: str) -> None:
            self.log_view.appendPlainText(text)
            self._set_activity("🐾 " + text)

        def _set_running(self, running: bool) -> None:
            self._running = running
            self.start_btn.setEnabled(not running)
            self.stop_btn.setEnabled(running)
            self.dock_buttons["run"].setEnabled(not running)
            self.dock_buttons["stop"].setEnabled(running)
            self.dock_buttons["models"].setEnabled(not running)
            for widget in (self.goal_edit, self.model_combo,
                           self.refresh_btn, self.confirm_combo,
                           self.dry_run_check, self.steps_spin,
                           *self.quick_buttons):
                widget.setEnabled(not running)
            self.paw_badge.pulsing = running
            self.paw_cursor.speed = 2.6 if running else 1.0
            if running:
                self._dots = 0
                self.status_pill.setText("🐾 Thinking locally")
            else:
                self.status_pill.setText("● Ready — local only")

        # -- actions -----------------------------------------------------
        def _refresh_models(self) -> None:
            self.refresh_btn.setEnabled(False)
            self.dock_buttons["models"].setEnabled(False)
            self.status_label.setText("正在读取 Ollama 模型列表…")
            self._loader = _ModelLoader(Config.from_env().ollama_url)
            self._loader.loaded.connect(self._on_models_loaded)
            self._loader.failed.connect(self._on_models_failed)
            self._loader.start()

        def _on_models_loaded(self, models) -> None:
            current = self.model_combo.currentText().strip()
            self.model_combo.clear()
            self.model_combo.addItems(models)
            if current:
                self.model_combo.setCurrentText(current)
            self.refresh_btn.setEnabled(True)
            self.dock_buttons["models"].setEnabled(True)
            self.status_label.setText(
                f"Ollama 里有 {len(models)} 个模型。" if models else
                "Ollama 里还没有模型，先 ollama pull qwen2.5vl:7b")
            self._log(f"模型列表：{', '.join(models) or '(none)'}")

        def _on_models_failed(self, message: str) -> None:
            self.refresh_btn.setEnabled(True)
            self.dock_buttons["models"].setEnabled(True)
            self.status_label.setText("读不到 Ollama，先确认它在运行。")
            self._log(f"❌ {message}")

        def _quick_start(self, goal: str) -> None:
            """One click: fill the goal box and start right away."""
            if self._running:
                return
            self.goal_edit.setText(goal)
            self._start()

        def _start(self) -> None:
            if self.worker is not None and self.worker.isRunning():
                return
            try:
                goal = validate_goal(self.goal_edit.text())
                cfg = build_gui_config(
                    self.model_combo.currentText(),
                    self.confirm_combo.currentData(),
                    self.dry_run_check.isChecked(),
                    self.steps_spin.value())
            except ValueError as e:
                QMessageBox.warning(self, "PawPilot", str(e))
                return
            self._log(f"▶ 目标：{goal}")
            self.status_label.setText("运行中…（停止在下一步边界生效）")
            self._set_running(True)
            self.worker = AgentWorker(goal, cfg, parent=self)
            self.worker.log.connect(self._log)
            self.worker.confirm_requested.connect(self._on_confirm)
            self.worker.finished_result.connect(self._on_finished)
            self.worker.start()
            if self.minimize_check.isChecked():
                self.showMinimized()

        def _stop(self) -> None:
            if self.worker is not None and self.worker.isRunning():
                self.worker.request_stop()
                self.stop_btn.setEnabled(False)
                self.dock_buttons["stop"].setEnabled(False)
                self.status_label.setText(
                    "正在停止…当前模型回复返回后就停，不会再执行动作。")
                self._log("⏹ 已请求停止。")

        def _on_confirm(self, description: str) -> None:
            box = QMessageBox(self)
            box.setWindowTitle("🐾 PawPilot 请求确认")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(f"PawPilot 想执行：\n\n{description}\n\n允许吗？")
            box.setStyleSheet(
                "QMessageBox{background:#141a38;}"
                "QLabel{color:#e6e9ff;}"
                "QPushButton{background:rgba(59,45,107,160);color:#e6e9ff;"
                "border:1px solid #3b2d6b;border-radius:8px;"
                "padding:6px 16px;}"
                "QPushButton:hover{border:1px solid #5eead4;}")
            allow = box.addButton("允许", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("拒绝并停止", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(box.buttons()[-1])  # default: refuse
            box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            box.exec()
            if self.worker is not None:
                self.worker.resolve_confirm(box.clickedButton() is allow)

        def _on_finished(self, result: AgentResult) -> None:
            self._log(format_result(result))
            self.status_label.setText(format_result(result))
            self._set_running(False)
            self.status_pill.setText(
                "✅ Done — local only" if result.status == "done"
                else "● Ready — local only")
            self.worker = None
            if self.isMinimized():
                self.showNormal()
                self.raise_()
                self.activateWindow()
            if self._close_when_done:
                self.close()

        def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming
            if self.worker is not None and self.worker.isRunning():
                answer = QMessageBox.question(
                    self, "PawPilot", "任务还在运行，停止并关闭吗？")
                if answer != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
                self._close_when_done = True
                self.worker.request_stop()
                event.ignore()  # _on_finished closes for real
                return
            event.accept()


def main(argv=None) -> int:
    if not QT_AVAILABLE:
        print("❌ GUI 需要 PySide6：pip install -r requirements-gui.txt",
              file=sys.stderr)
        return 1
    app = QApplication(list(argv) if argv is not None else sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
