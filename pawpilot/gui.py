"""PySide6 GUI client: goal input, start/stop, log, confirm dialog, model picker.

The GUI is a thin shell over the existing :class:`~pawpilot.agent.Agent`:
the agent runs in a worker thread, its ``print_fn`` becomes log lines, and
its ``confirm_fn`` blocks the worker until the user answers the confirmation
dialog on the main thread. The stop button sets an event the agent checks
before every step (and releases a pending confirmation as "no"), so a stop
takes effect at the next step boundary — a model call already in flight
cannot be cancelled, but nothing executes after it returns.

Pure helpers (config building, the confirm gate, result formatting) do not
need Qt, so they are unit-tested headless. Qt classes are only defined when
PySide6 is installed::

    pip install -r requirements-gui.txt
    python -m pawpilot --gui        # or: pawpilot-gui
"""
from __future__ import annotations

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
    from PySide6.QtCore import QObject, QThread, Qt, Signal
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit,
        QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
        QVBoxLayout, QWidget,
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
        raise ValueError("先输入目标，例如：open notepad and type hello")
    return goal


def format_result(result: AgentResult) -> str:
    label = STATUS_LABELS.get(result.status, result.status)
    text = f"{label}（{result.steps_taken} 步）"
    if result.message and result.status != "done":
        text += f"：{result.message}"
    return text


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

    class MainWindow(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle(f"🐾 PawPilot {__version__}")
            self.resize(720, 560)
            self.worker: AgentWorker | None = None
            self._loader: _ModelLoader | None = None
            self._close_when_done = False
            base = Config.from_env()

            self.goal_edit = QLineEdit()
            self.goal_edit.setPlaceholderText(
                "目标，例如：open notepad and type hello pawpilot")
            self.goal_edit.returnPressed.connect(self._start)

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

            self.start_btn = QPushButton("▶ 开始")
            self.start_btn.clicked.connect(self._start)
            self.stop_btn = QPushButton("⏹ 停止")
            self.stop_btn.setEnabled(False)
            self.stop_btn.clicked.connect(self._stop)

            self.status_label = QLabel("就绪。截图只在本机处理，不上传。")
            self.log_view = QPlainTextEdit()
            self.log_view.setReadOnly(True)
            self.log_view.setPlaceholderText("日志…")

            form = QVBoxLayout()
            form.addWidget(QLabel("目标"))
            form.addWidget(self.goal_edit)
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
            form.addWidget(self.status_label)
            form.addWidget(self.log_view, 1)
            container = QWidget()
            container.setLayout(form)
            self.setCentralWidget(container)

        # -- helpers -----------------------------------------------------
        def _log(self, text: str) -> None:
            self.log_view.appendPlainText(text)

        def _set_running(self, running: bool) -> None:
            self.start_btn.setEnabled(not running)
            self.stop_btn.setEnabled(running)
            for widget in (self.goal_edit, self.model_combo,
                           self.refresh_btn, self.confirm_combo,
                           self.dry_run_check, self.steps_spin):
                widget.setEnabled(not running)

        # -- actions -----------------------------------------------------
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
            self.refresh_btn.setEnabled(True)
            self.status_label.setText(
                f"Ollama 里有 {len(models)} 个模型。" if models else
                "Ollama 里还没有模型，先 ollama pull qwen2.5vl:7b")
            self._log(f"模型列表：{', '.join(models) or '(none)'}")

        def _on_models_failed(self, message: str) -> None:
            self.refresh_btn.setEnabled(True)
            self.status_label.setText("读不到 Ollama，先确认它在运行。")
            self._log(f"❌ {message}")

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
                self.status_label.setText(
                    "正在停止…当前模型回复返回后就停，不会再执行动作。")
                self._log("⏹ 已请求停止。")

        def _on_confirm(self, description: str) -> None:
            box = QMessageBox(self)
            box.setWindowTitle("🐾 PawPilot 请求确认")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(f"PawPilot 想执行：\n\n{description}\n\n允许吗？")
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
