"""Build a single-file Windows PawPilot.exe with PyInstaller.

    pip install -r requirements-gui.txt pyinstaller
    python build_gui.py            # -> dist/PawPilot.exe

The exe bundles Python + PySide6 + PawPilot. It does NOT bundle Ollama or
any model: the target machine still needs Ollama running with a vision
model pulled (``ollama pull qwen2.5vl:7b``). Build on Windows to get a
Windows exe; PyInstaller does not cross-compile.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))


def build_command(python: str | None = None) -> list[str]:
    return [
        python or sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--onefile", "--windowed",
        "--name", "PawPilot",
        # Bubu exe icon; main() generates app.ico from the embedded
        # PNG (pawpilot/icon.py) if it is not already there.
        "--icon", os.path.join(ROOT, "app.ico"),
        "--collect-submodules", "pawpilot",
        os.path.join(ROOT, "pawpilot_gui.py"),
    ]


def missing_requirements() -> list[str]:
    return [name for name in ("PyInstaller", "PySide6")
            if importlib.util.find_spec(name) is None]


def main() -> int:
    missing = missing_requirements()
    if missing:
        print(f"❌ 缺少 {', '.join(missing)}，先装：\n"
              "   pip install -r requirements-gui.txt pyinstaller",
              file=sys.stderr)
        return 1
    from pawpilot.icon import ensure_app_ico
    ensure_app_ico(ROOT)
    print("🔨 正在打包 dist/PawPilot.exe（第一次要几分钟）…")
    result = subprocess.run(build_command(), cwd=ROOT)
    if result.returncode == 0:
        exe = os.path.join(ROOT, "dist",
                           "PawPilot.exe" if os.name == "nt" else "PawPilot")
        print(f"✅ 打包完成：{exe}\n"
              "   注意：Ollama 和模型不在 exe 里，目标电脑仍需装 Ollama 并 "
              "ollama pull qwen2.5vl:7b")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
