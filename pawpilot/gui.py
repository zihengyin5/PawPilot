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

from . import __version__
from .agent import Agent, AgentResult
from .config import CONFIRM_MODES, Config
from .executor import make_executor
from .icon import icon_png_bytes
from .ollama_client import OllamaClient, OllamaError
from .planner import Planner
from .safety import needs_confirmation
from .screen import capture

try:  # Qt is optional: the CLI must keep working without it.
    from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal
    from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPixmap
    from PySide6.QtWidgets import (
        QApplication, QFrame, QHBoxLayout, QLabel,
        QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
        QPushButton, QSpinBox, QVBoxLayout,
    )
    from .glass_widgets import GlassBackdrop, GlassCheckBox, GlassComboBox, line_icon, shadow
    QT_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only without PySide6
    QT_AVAILABLE = False

CONFIRM_MODE_OPTIONS = (
    ("risky", "危险动作先确认（推荐）"),
    ("always", "每一步都确认"),
    ("never", "不确认，直接执行（危险）"),
)

STATUS_LABELS = {
    "done": "完成",
    "stopped_by_user": "已拒绝该动作，停止",
    "emergency_stop": "已停止",
    "max_steps": "达到最大步数",
    "planner_failed": "模型输出无法解析",
    "stuck": "卡住了，已停止",
    "error": "出错",
}

GOAL_EXAMPLES = (
    "打开记事本，写一句 hello pawpilot",
    "打开计算器，算 128 × 46",
    "打开浏览器，搜索本地 AI",
    "打开文件资源管理器",
    "open notepad and type hello pawpilot",
)

# One-click common tasks: (button label, goal). Clicking fills the goal
# box and starts immediately.
QUICK_TASKS = (
    ("记事本写字", "打开记事本，写一句 hello pawpilot"),
    ("计算器", "打开计算器，算 128 × 46"),
    ("浏览器搜索", "打开浏览器，搜索本地 AI"),
    ("文件管理", "打开文件资源管理器"),
    ("画图", "打开画图"),
    ("系统设置", "打开设置"),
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
        self.ask_fn(action.confirmation_text())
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
                self.log.emit(f"错误：{e}")
                self.finished_result.emit(
                    AgentResult("error", 0, [], str(e)))
                return
            self.log.emit(
                f"PawPilot {__version__} | model {cfg.model} | "
                f"Ollama {cfg.ollama_url} ({len(installed)} model(s) installed)")
            if cfg.dry_run:
                self.log.emit("Dry-run：只规划不操作鼠标键盘。")
            elif cfg.confirm_mode == "never":
                self.log.emit("注意：不确认模式，动作直接执行，"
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
                self.log.emit(f"错误：{e}")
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
    QPushButton#quick { padding: 0 7px; }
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

    _TASK_ICONS = (
        "M5 3h14v18H5z M9 8h6 M9 12h6 M9 16h3",
        "M4 2h16v20H4z M8 7h8 M8 12h1 M12 12h1 M16 12h.1 M8 17h1 M12 17h1 M16 17h.1",
        "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6",
        "M2 5h7l2 3h11v12H2z M2 11h20",
        "M14 6l4 4 M3 21l5-1L21 7l-4-4L4 16z",
        "M3 6h5m5 0h8M3 18h10m5 0h3 M8 6a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0 M13 18a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0",
    )

    class MainWindow(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setWindowTitle(f"PawPilot {__version__}")
            self.setWindowIcon(bubu_icon())
            self.resize(960, 690)
            self.setMinimumSize(760, 590)
            self.setStyleSheet(_STYLE)
            self.worker: AgentWorker | None = None
            self._loader: _ModelLoader | None = None
            self._close_when_done = False
            self._running = False
            base = Config.from_env()

            self.goal_edit = QLineEdit()
            self.goal_edit.setObjectName("goal")
            self.goal_edit.setPlaceholderText(
                "例如：打开记事本，写一句 hello")
            self.goal_edit.setMinimumHeight(48)
            self.goal_edit.returnPressed.connect(self._start)

            self.quick_buttons = []
            for index, (label, goal) in enumerate(QUICK_TASKS):
                btn = QPushButton(label)
                btn.setObjectName("quick")
                btn.setIcon(line_icon(_TASK_ICONS[index]))
                btn.setToolTip(f"一键开始：{goal}")
                btn.clicked.connect(
                    lambda _checked=False, g=goal: self._quick_start(g))
                self.quick_buttons.append(btn)

            self.model_combo = GlassComboBox()
            self.model_combo.setEditable(True)
            self.model_combo.addItem(base.model)
            self.model_combo.setCurrentText(base.model)
            self.refresh_btn = QPushButton("刷新模型")
            self.refresh_btn.clicked.connect(self._refresh_models)

            self.confirm_combo = GlassComboBox()
            for mode, label in CONFIRM_MODE_OPTIONS:
                self.confirm_combo.addItem(label, mode)

            self.dry_run_check = GlassCheckBox("仅预演，不执行操作")
            self.minimize_check = GlassCheckBox("开始后最小化，仍显示确认框")
            self.minimize_check.setChecked(True)
            self.steps_spin = QSpinBox()
            self.steps_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            self.steps_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.steps_spin.setRange(1, 500)
            self.steps_spin.setValue(50)

            self.start_btn = QPushButton("开始")
            self.start_btn.setIcon(line_icon("M6 3l14 9L6 21z", "white"))
            self.start_btn.setObjectName("start")
            self.start_btn.setMinimumHeight(40)
            self.start_btn.clicked.connect(self._start)
            self.stop_btn = QPushButton("停止")
            self.stop_btn.setIcon(line_icon("M5 5h14v14H5z", "#bf3448"))
            self.stop_btn.setEnabled(False)
            self.stop_btn.setObjectName("stop")
            self.stop_btn.clicked.connect(self._stop)

            self.status_label = QLabel("就绪 · 截图将发送至配置的 Ollama 服务")
            self.status_label.setObjectName("muted")
            self.log_view = QPlainTextEdit()
            self.log_view.setReadOnly(True)
            self.log_view.setPlaceholderText("开始后，这里会显示规划、验证和执行结果。")
            self.log_view.setMaximumBlockCount(1500)
            self.status_label.setTextFormat(Qt.TextFormat.PlainText)
            self.status_label.setWordWrap(False)
            self.status_label.setMinimumWidth(1)
            self.status_label.setMaximumHeight(48)
            self.status_pill = QLabel("就绪")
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
            subtitle = QLabel(f"本地 AI 桌面助手  ·  {__version__}")
            subtitle.setObjectName("muted")
            banner = QFrame()
            banner.setObjectName("header")
            header = QHBoxLayout(banner)
            header.setContentsMargins(14, 12, 14, 12)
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
            branding.addWidget(subtitle)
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
                layout.setContentsMargins(19, 15, 19, 17)
                layout.setSpacing(9)
                label = QLabel(caption)
                label.setObjectName("section")
                heading = QHBoxLayout()
                heading.addWidget(label)
                if status is not None:
                    heading.addStretch()
                    heading.addWidget(status)
                layout.addLayout(heading)
                return card, layout

            self.card, form = panel("任务目标")
            form.addStretch(1)
            form.addWidget(self.goal_edit)
            form.addStretch(3)
            quick_label = QLabel("快捷任务 · 点击即开始")
            quick_label.setObjectName("muted")
            form.addWidget(quick_label)
            for i in range(0, len(self.quick_buttons), 3):
                if i:
                    form.addStretch(1)
                row = QHBoxLayout()
                for btn in self.quick_buttons[i:i + 3]:
                    row.addWidget(btn, 1)
                form.addLayout(row)
            form.addStretch(3)
            row = QHBoxLayout()
            row.addWidget(self.start_btn, 2)
            row.addWidget(self.stop_btn, 1)
            form.addLayout(row)

            settings, options = panel("运行选项")
            options.addStretch(1)
            row = QHBoxLayout()
            row.addWidget(self.model_combo, 1)
            row.addWidget(self.refresh_btn)
            options.addLayout(row)
            options.addStretch(1)
            options.addWidget(self.confirm_combo)
            options.addStretch(1)
            row = QHBoxLayout()
            row.addWidget(QLabel("最大步数"))
            row.addStretch()
            stepper = QFrame()
            stepper.setObjectName("steps")
            segments = QHBoxLayout(stepper)
            segments.setContentsMargins(2, 1, 2, 1)
            segments.setSpacing(0)
            row.addWidget(stepper)
            self.step_buttons = []
            for symbol, name, change in (("−", "减少步数", self.steps_spin.stepDown),
                                         ("+", "增加步数", self.steps_spin.stepUp)):
                button = QPushButton(symbol)
                button.setAccessibleName(name)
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
            self.model_combo.setAccessibleName("视觉模型")
            self.confirm_combo.setAccessibleName("确认模式")
            self.steps_spin.setAccessibleName("最大步数")

            columns = QHBoxLayout()
            columns.setSpacing(16)
            columns.addWidget(self.card, 3)
            columns.addWidget(settings, 2)
            log_card, log = panel("运行记录", self.status_label)
            log.setContentsMargins(19, 12, 19, 14)
            log.addWidget(self.log_view, 1)
            root_layout = QVBoxLayout()
            root_layout.setContentsMargins(20, 16, 20, 16)
            root_layout.setSpacing(14)
            root_layout.addWidget(banner)
            root_layout.addLayout(columns, 2)
            root_layout.addWidget(log_card, 1)
            container = GlassBackdrop()
            container.setObjectName("root")
            container.setLayout(root_layout)
            self.setCentralWidget(container)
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

        def _set_running(self, running: bool) -> None:
            self._running = running
            self.start_btn.setEnabled(not running)
            self.stop_btn.setEnabled(running)
            for widget in (self.goal_edit, self.model_combo,
                           self.refresh_btn, self.confirm_combo,
                           self.dry_run_check, self.minimize_check, self.steps_spin,
                           *self.step_buttons, *self.quick_buttons):
                widget.setEnabled(not running)
            self.status_pill.setText("运行中" if running else "就绪")

        def _refresh_models(self) -> None:
            self.refresh_btn.setEnabled(False)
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
            self.refresh_btn.setEnabled(not self._running)
            self.status_label.setText(
                f"Ollama 里有 {len(models)} 个模型。" if models else
                "Ollama 里还没有模型，先 ollama pull qwen2.5vl:7b")
            self._log(f"模型列表：{', '.join(models) or '(none)'}")

        def _on_models_failed(self, message: str) -> None:
            self.refresh_btn.setEnabled(not self._running)
            self.status_label.setText("读不到 Ollama，先确认它在运行。")
            self._log(f"错误：{message}")

        def _quick_start(self, goal: str) -> None:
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
            if cfg.confirm_mode == "never" and not cfg.dry_run:
                answer = QMessageBox.warning(
                    self, "确认自动执行", "本次任务将直接点击、输入和启动应用，期间不再询问。继续吗？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)
                if answer != QMessageBox.StandardButton.Yes:
                    return
            self._log(f"目标：{goal}")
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
                self.status_label.setText(
                    "正在停止…当前模型回复返回后就停，不会再执行动作。")
                self._log("已请求停止。")

        def _on_confirm(self, description: str) -> None:
            box = QMessageBox(self)
            box.setWindowTitle("PawPilot 请求确认")
            box.setIcon(QMessageBox.Icon.Question)
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setText(f"PawPilot 想执行：\n\n{description}\n\n允许吗？")
            allow = box.addButton("允许", QMessageBox.ButtonRole.AcceptRole)
            deny = box.addButton("拒绝并停止", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(deny)
            box.setEscapeButton(deny)
            box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            box.exec()
            if self.worker is not None:
                self.worker.resolve_confirm(box.clickedButton() is allow)

        def _on_finished(self, result: AgentResult) -> None:
            self._log(format_result(result))
            self.status_label.setText(STATUS_LABELS.get(result.status, result.status))
            self._set_running(False)
            self.status_pill.setText(STATUS_LABELS.get(result.status, "已结束"))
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
                event.ignore()
                return
            event.accept()


def main(argv=None) -> int:
    if not QT_AVAILABLE:
        print("GUI 需要 PySide6：pip install -r requirements-gui.txt",
              file=sys.stderr)
        return 1
    app = QApplication(list(argv) if argv is not None else sys.argv)
    app.setWindowIcon(bubu_icon())
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
