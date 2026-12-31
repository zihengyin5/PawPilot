"""Interface language and local GUI preferences. Goal parsing is independent."""
from __future__ import annotations

import json
import locale
import os
from pathlib import Path

LANGUAGES = {"en": "English", "zh": "中文", "ja": "日本語"}

# Each row is English, Chinese, Japanese. Keep placeholders identical.
_ROWS = {
    "subtitle": ("Local desktop assistant", "本地桌面助手", "ローカルデスクトップ助手"),
    "language": ("Language", "语言", "言語"),
    "goal": ("Goal", "任务目标", "目標"),
    "example": ("Open Notepad and type hello", "打开记事本，输入你好", "メモ帳を開いて、こんにちはと入力"),
    "quick": ("Quick launch · one click", "快捷启动 · 点击即打开", "クイック起動 · ワンクリック"),
    "quick_tip": ("Open {app} directly", "直接打开{app}", "{app}を直接開く"),
    "options": ("Run options", "运行选项", "実行設定"),
    "refresh": ("Refresh", "刷新模型", "更新"),
    "model": ("Vision model", "视觉模型", "視覚モデル"),
    "mode": ("Confirmation", "确认模式", "確認モード"),
    "risky": ("Confirm risky actions", "危险动作先确认（推荐）", "危険な操作を確認（推奨）"),
    "always": ("Confirm every action", "每一步都确认", "毎回確認"),
    "never": ("No confirmation (risky)", "不确认，直接执行（危险）", "確認なし（危険）"),
    "steps": ("Max steps", "最大步数", "最大ステップ数"),
    "less": ("Fewer steps", "减少步数", "ステップ数を減らす"),
    "more": ("More steps", "增加步数", "ステップ数を増やす"),
    "dry": ("Dry run only", "仅预演，不执行操作", "プレビューのみ"),
    "minimize": ("Minimize on start", "开始后最小化，仍显示确认框", "開始時に最小化"),
    "start": ("Start", "开始", "開始"),
    "stop": ("Stop", "停止", "停止"),
    "log": ("Activity", "运行记录", "実行ログ"),
    "log_hint": ("Plans and results appear here.", "这里会显示规划、验证和执行结果。", "計画、検証、実行結果がここに表示されます。"),
    "ready_hint": ("Ready · screenshots stay local", "就绪 · 截图仅在本机处理", "準備完了 · 画面の処理は端末内のみ"),
    "ready": ("Ready", "就绪", "準備完了"),
    "running": ("Running", "运行中", "実行中"),
    "running_hint": ("Running · Stop takes effect before the next action", "运行中 · 停止在下一步生效", "実行中 · 次の操作の前に停止できます"),
    "stopping": ("Stopping after the current request…", "正在停止，等待当前请求返回…", "処理の完了を待って停止します…"),
    "stop_requested": ("Stop requested.", "已请求停止。", "停止を要求しました。"),
    "done": ("Done", "完成", "完了"),
    "stopped_by_user": ("Action refused", "已拒绝该动作，停止", "操作を拒否して停止"),
    "emergency_stop": ("Stopped", "已停止", "停止しました"),
    "max_steps": ("Step limit reached", "达到最大步数", "ステップ上限に到達"),
    "planner_failed": ("Invalid model output", "模型输出无法解析", "モデルの出力を解析できません"),
    "stuck": ("No progress", "卡住了，已停止", "進展がないため停止"),
    "error": ("Error", "出错", "エラー"),
    "result": ("{status} ({n} steps)", "{status}（{n} 步）", "{status}（{n} ステップ）"),
    "empty_goal": ("Enter a goal or choose a quick launch.", "请输入目标或点击快捷启动。", "目標を入力するかクイック起動を選んでください。"),
    "goal_prompt": ("Goal > ", "目标 > ", "目標 > "),
    "confirm": ("PawPilot requests approval", "PawPilot 请求确认", "PawPilot の操作確認"),
    "question": ("Allow PawPilot to perform this action?\n\n{action}", "允许 PawPilot 执行以下操作吗？\n\n{action}", "PawPilot にこの操作を許可しますか？\n\n{action}"),
    "allow": ("Allow", "允许", "許可"),
    "deny": ("Refuse and stop", "拒绝并停止", "拒否して停止"),
    "cancel": ("Cancel", "取消", "キャンセル"),
    "auto_title": ("Confirm automatic execution", "确认自动执行", "自動実行の確認"),
    "auto": ("Allow clicks, typing and launches without further prompts?", "本次任务将直接点击、输入和启动应用，期间不再询问。继续吗？", "以降、確認せずにクリック、入力、アプリ起動を許可しますか？"),
    "close": ("Stop the running task and close?", "任务还在运行，停止并关闭吗？", "実行中のタスクを停止して閉じますか？"),
    "loading": ("Loading Ollama models…", "正在读取 Ollama 模型列表…", "Ollama のモデルを読み込み中…"),
    "models": ("Installed models ({n})", "已安装 {n} 个模型", "インストール済みモデル（{n} 件）"),
    "no_models": ("No models installed. Run ollama pull qwen2.5vl:7b", "暂无模型，请运行 ollama pull qwen2.5vl:7b", "モデルがありません。ollama pull qwen2.5vl:7b を実行してください"),
    "offline": ("Check that Ollama is running.", "请确认 Ollama 正在运行。", "Ollama が起動しているか確認してください。"),
    "need_qt": ("Install PySide6 with", "请安装 PySide6", "PySide6 をインストールしてください"),
    "bad_model": ("Enter a model name.", "请输入模型名称。", "モデル名を入力してください。"),
    "forbidden": ("Launch not allowed", "禁止启动该程序", "この起動は許可されていません"),
    "launch_failed": ("Could not open {app}. Tried {targets}", "无法打开{app}。已尝试 {targets}", "{app}を開けませんでした。試行先 {targets}"),
    "opened": ("Opened {app} via {target}", "已打开{app}，使用 {target}", "{app}を開きました（{target}）"),
    "preview": ("[dry-run] {detail}", "[预演] {detail}", "[プレビュー] {detail}"),
    "launch": ("Open {app}", "打开{app}", "{app}を開く"),
    "click": ("Click", "点击", "クリック"),
    "double_click": ("Double-click", "双击", "ダブルクリック"),
    "right_click": ("Right-click", "右键点击", "右クリック"),
    "move": ("Move pointer", "移动指针", "ポインター移動"),
    "type": ("Type", "输入", "入力"),
    "key": ("Press", "按键", "キー"),
    "hotkey": ("Shortcut", "快捷键", "ショートカット"),
    "scroll": ("Scroll", "滚动", "スクロール"),
    "wait": ("Wait", "等待", "待機"),
    "saved": ("Saved screenshot", "已保存截图", "スクリーンショットを保存しました"),
    "verified": ("Verified", "验证通过", "確認済み"),
    "corrected": ("Correcting click", "调整点击位置", "クリック位置を補正"),
    "blocked": ("Blocked click. Replanning.", "已阻止点击，重新规划。", "クリックを中止し再計画します。"),
    "countdown": ("Starting in {n:g}s. Ctrl+C to abort.", "{n:g} 秒后开始，Ctrl+C 可中止。", "{n:g} 秒後に開始します。Ctrl+C で中止できます。"),
    "stop_file": ("Stop file detected", "检测到停止文件", "停止ファイルを検出しました"),
    "unsafe": ("Actions run without approval. Move the mouse to a corner to stop desktop control.", "自动执行，移鼠标至屏幕角落可急停。", "確認なしで実行します。マウスを画面の隅に移動すると操作が停止します。"),
    "dry_notice": ("Dry run. Actions will only be printed.", "预演模式，仅显示操作。", "プレビューです。操作内容のみ表示します。"),
    "ollama_down": ("Cannot reach Ollama at {url}. Run ollama serve.", "无法连接 {url}，请运行 ollama serve。", "{url} に接続できません。ollama serve を実行してください。"),
    "ollama_error": ("Ollama request failed", "Ollama 请求失败", "Ollama のリクエストに失敗しました"),
    "bad_response": ("Unexpected Ollama response", "Ollama 响应格式错误", "Ollama の応答が不正です"),
    "model_missing": ("Model {model} is missing. Run ollama pull {model}", "未安装模型 {model}，请运行 ollama pull {model}", "モデル {model} がありません。ollama pull {model} を実行してください"),
    "model_timeout": ("No model response within {n:g}s", "模型在 {n:g} 秒内未响应", "{n:g} 秒以内にモデルの応答がありませんでした"),
    "invalid": ("Invalid setting", "设置无效", "設定が無効です"),
    "desktop": ("Screen capture needs a desktop session.", "截图需要桌面会话。", "画面の取得にはデスクトップセッションが必要です。"),
    "corner": ("Emergency stop at screen corner", "鼠标到达屏幕角落，已急停", "マウスが画面の隅に移動したため緊急停止しました"),
    "local_only": ("Ollama must use a loopback address.", "Ollama 必须使用本机回环地址。", "Ollama にはループバックアドレスを指定してください。"),
    "checked": ("Ollama and model are ready.", "Ollama 和模型已就绪。", "Ollama とモデルの準備ができました。"),
    "description": ("PawPilot — launch apps directly and automate tasks with local vision.", "PawPilot — 直接启动应用，用本地视觉模型完成任务。", "PawPilot — アプリを直接起動し、ローカル視覚モデルでタスクを自動化します。"),
    "help": ("Show help and exit", "显示帮助并退出", "ヘルプを表示して終了"),
    "version": ("Show version", "显示版本", "バージョン表示"),
    "url": ("Local Ollama URL", "本机 Ollama 地址", "ローカル Ollama URL"),
    "confirm_help": ("Confirm all, risky (default) or no actions", "确认所有、危险（默认）或不确认操作", "常に確認、危険時のみ（既定）、確認なし"),
    "yes_help": ("Disable confirmations", "跳过所有确认", "確認を無効にする"),
    "countdown_help": ("Delay before starting (seconds)", "开始前倒计时（秒）", "開始までの秒数"),
    "stop_help": ("Stop when this file appears", "此文件出现时停止", "このファイルを検出したら停止"),
    "save_help": ("Save screenshots to DIR", "保存截图到 DIR", "画面を DIR に保存"),
    "timeout": ("Model timeout (seconds)", "模型超时（秒）", "モデルのタイムアウト（秒）"),
    "width": ("Screenshot width", "截图宽度", "画面の幅"),
    "grid": ("Disable full-screen grid", "关闭全屏网格", "全画面グリッドを無効化"),
    "verify": ("Skip click verification", "跳过点击验证", "クリック検証を省略"),
    "repeat": ("Max clicks per target", "同一目标最多点击次数", "同じ対象のクリック上限"),
    "gui": ("Open GUI", "打开图形界面", "GUI を開く"),
    "check": ("Check local Ollama and model", "检查本机 Ollama 和模型", "ローカル Ollama とモデルを確認"),
    "list": ("List installed models", "列出已安装模型", "インストール済みモデルを表示"),
}

STRINGS = {lang: {key: row[i] for key, row in _ROWS.items()}
           for i, lang in enumerate(LANGUAGES)}


def t(key, lang="en", **values):
    text = STRINGS.get(lang, {}).get(key, STRINGS["en"].get(key, key))
    return text.format(**values) if values else text


def detect_language(environ=None, locale_name=None):
    env = os.environ if environ is None else environ
    for key in ("PAWPILOT_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        code = env.get(key, "")[:2].lower()
        if code in LANGUAGES:
            return code
    if locale_name is None:
        locale_name = locale.getlocale()[0] or ""
    code = locale_name[:2].lower()
    return code if code in LANGUAGES else "en"


def _path():
    root = os.getenv("APPDATA") or os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(root) / "PawPilot" / "language.json"


def load_language(path=None):
    try:
        data = json.loads((Path(path) if path else _path()).read_text(encoding="utf-8"))
        if isinstance(data, str) and data in LANGUAGES:
            return data
    except (ValueError, OSError):
        pass
    return detect_language()


def save_language(lang, path=None):
    if lang not in LANGUAGES:
        raise ValueError(lang)
    file = Path(path) if path else _path()
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(lang), encoding="utf-8")
