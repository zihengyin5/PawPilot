"""Allowlisted apps and deterministic launch resolution. No desktop imports."""
from __future__ import annotations

import ntpath
from dataclasses import dataclass
from urllib.parse import quote


@dataclass(frozen=True)
class AppSpec:
    key: str
    en: str
    zh: str
    ja: str
    aliases: tuple[str, ...] = ()
    program: str = ""  # legacy internal launch token, never a user-supplied path
    protocol: str = ""
    exes: tuple[str, ...] = ()
    paths: tuple[str, ...] = ()
    shortcuts: tuple[str, ...] = ()
    web: str = ""
    search: str = ""

    @property
    def token(self):
        return self.program or self.key

    @property
    def names(self):
        return (self.key, self.en, self.zh, self.ja, *self.aliases)

    def label(self, lang):
        return {"zh": self.zh, "ja": self.ja}.get(lang, self.en)

    def search_url(self, query):
        if not self.search or not query.strip():
            raise ValueError("Unsupported or empty search")
        return self.search.format(q=quote(query, safe=""))


_SPECS = (
    AppSpec("bilibili", "Bilibili", "哔哩哔哩", "ビリビリ",
            ("B站", "哔哩", "哔哩哔哩客户端", "ビリビリ動画", "bili"),
            exes=("bilibili.exe", "哔哩哔哩.exe"),
            paths=("bilibili/bilibili.exe", "哔哩哔哩/bilibili.exe",
                   "哔哩哔哩/哔哩哔哩.exe", "bilibili/哔哩哔哩.exe"),
            shortcuts=("哔哩哔哩", "Bilibili", "哔哩哔哩客户端", "Bilibili Desktop"),
            web="https://www.bilibili.com",
            search="https://search.bilibili.com/all?keyword={q}"),
    AppSpec("youtube", "YouTube", "YouTube", "YouTube", ("油管", "ユーチューブ", "yt"),
            web="https://www.youtube.com",
            search="https://www.youtube.com/results?search_query={q}"),
    AppSpec("github", "GitHub", "GitHub", "GitHub", ("ギットハブ", "git hub"),
            web="https://github.com", search="https://github.com/search?q={q}"),
    AppSpec("x", "X", "X", "X", ("twitter", "推特", "ツイッター", "エックス"),
            web="https://x.com"),
    AppSpec("chatgpt", "ChatGPT", "ChatGPT", "ChatGPT", ("chat gpt", "チャットGPT"),
            shortcuts=("ChatGPT",), web="https://chatgpt.com"),
    AppSpec("google", "Google", "谷歌", "Google", ("グーグル", "谷歌搜索", "Google Search"),
            web="https://www.google.com", search="https://www.google.com/search?q={q}"),
    AppSpec("wechat", "WeChat", "微信", "WeChat", ("weixin", "ウィーチャット"),
            exes=("Weixin.exe", "WeChat.exe"),
            paths=("Tencent/Weixin/Weixin.exe", "Tencent/WeChat/WeChat.exe"),
            shortcuts=("微信", "WeChat", "Weixin")),
    AppSpec("qq", "QQ", "QQ", "QQ", ("腾讯QQ", "テンセントQQ"),
            exes=("QQ.exe",), paths=("Tencent/QQNT/QQ.exe", "Tencent/QQ/Bin/QQ.exe"),
            shortcuts=("QQ", "腾讯QQ")),
    AppSpec("steam", "Steam", "Steam", "Steam", ("蒸汽平台", "スチーム"),
            protocol="steam://open/main", exes=("steam.exe",), paths=("Steam/steam.exe",),
            shortcuts=("Steam",), web="https://store.steampowered.com"),
    AppSpec("discord", "Discord", "Discord", "Discord", ("ディスコード",),
            protocol="discord://", exes=("Discord.exe",), shortcuts=("Discord",),
            web="https://discord.com/app"),
    AppSpec("spotify", "Spotify", "Spotify", "Spotify", ("スポティファイ",),
            protocol="spotify:", exes=("Spotify.exe",), paths=("Spotify/Spotify.exe",),
            shortcuts=("Spotify",), web="https://open.spotify.com"),
    AppSpec("vscode", "VS Code", "VS Code", "VS Code", ("visual studio code", "ブイエスコード"),
            program="code", exes=("Code.exe",), paths=("Microsoft VS Code/Code.exe",),
            shortcuts=("Visual Studio Code", "VS Code")),
    AppSpec("chrome", "Chrome", "谷歌浏览器", "Chrome",
            ("Google Chrome", "谷歌chrome", "chrome浏览器", "クローム"),
            exes=("chrome.exe",), paths=("Google/Chrome/Application/chrome.exe",),
            shortcuts=("Google Chrome", "Chrome")),
    AppSpec("edge", "Edge", "Edge", "Edge",
            ("browser", "浏览器", "ブラウザ", "ブラウザー", "Edge浏览器", "エッジ"),
            program="msedge", exes=("msedge.exe",),
            paths=("Microsoft/Edge/Application/msedge.exe",), shortcuts=("Microsoft Edge",)),
    AppSpec("firefox", "Firefox", "火狐浏览器", "Firefox", ("火狐", "ファイアフォックス"),
            exes=("firefox.exe",), paths=("Mozilla Firefox/firefox.exe",),
            shortcuts=("Firefox", "Mozilla Firefox")),
    AppSpec("notepad", "Notepad", "记事本", "メモ帳", exes=("notepad.exe",),
            shortcuts=("Notepad", "记事本", "メモ帳")),
    AppSpec("calculator", "Calculator", "计算器", "電卓", ("calc",),
            program="calc", exes=("calc.exe",), shortcuts=("Calculator", "计算器", "電卓")),
    AppSpec("paint", "Paint", "画图", "ペイント", ("mspaint",),
            program="mspaint", exes=("mspaint.exe",), shortcuts=("Paint", "画图", "ペイント")),
    AppSpec("explorer", "Files", "文件管理", "ファイル",
            ("file explorer", "资源管理器", "文件管理器", "文件资源管理器", "エクスプローラー", "エクスプローラ"),
            exes=("explorer.exe",), shortcuts=("File Explorer", "文件资源管理器", "エクスプローラー")),
    AppSpec("settings", "Settings", "设置", "設定", ("system settings", "系统设置", "システム設定"),
            program="ms-settings:", protocol="ms-settings:"),
    AppSpec("taskmgr", "Task Manager", "任务管理器", "タスクマネージャー",
            ("タスクマネージャ",), exes=("taskmgr.exe",), shortcuts=("Task Manager", "任务管理器")),
    AppSpec("word", "Word", "Word", "ワード", ("微软Word",), program="winword",
            exes=("WINWORD.EXE",), paths=("Microsoft Office/root/Office16/WINWORD.EXE",),
            shortcuts=("Word", "Microsoft Word")),
    AppSpec("excel", "Excel", "Excel", "エクセル", ("微软Excel",), exes=("EXCEL.EXE",),
            paths=("Microsoft Office/root/Office16/EXCEL.EXE",), shortcuts=("Excel", "Microsoft Excel")),
    AppSpec("powerpoint", "PowerPoint", "PowerPoint", "パワーポイント", ("ppt", "微软PowerPoint"),
            program="powerpnt", exes=("POWERPNT.EXE",),
            paths=("Microsoft Office/root/Office16/POWERPNT.EXE",),
            shortcuts=("PowerPoint", "Microsoft PowerPoint")),
    AppSpec("cmd", "Command Prompt", "命令提示符", "コマンドプロンプト", exes=("cmd.exe",),
            shortcuts=("Command Prompt", "命令提示符", "コマンドプロンプト")),
    AppSpec("powershell", "PowerShell", "PowerShell", "PowerShell", ("パワーシェル",),
            exes=("powershell.exe",), shortcuts=("Windows PowerShell", "PowerShell")),
    AppSpec("control", "Control Panel", "控制面板", "コントロールパネル",
            exes=("control.exe",), shortcuts=("Control Panel", "控制面板", "コントロールパネル")),
)
APPS = {spec.key: spec for spec in _SPECS}
PROGRAMS = {spec.token: spec for spec in _SPECS}


# Windows inbox programs, relative to %SystemRoot%. A bare name handed to
# ShellExecute is searched in the current directory first, so a stray
# notepad.exe beside PawPilot would run instead of the real one.
_SYSTEM_EXES = {
    "notepad.exe": r"System32\notepad.exe",
    "calc.exe": r"System32\calc.exe",
    "mspaint.exe": r"System32\mspaint.exe",
    "taskmgr.exe": r"System32\taskmgr.exe",
    "cmd.exe": r"System32\cmd.exe",
    "control.exe": r"System32\control.exe",
    "powershell.exe": r"System32\WindowsPowerShell\v1.0\powershell.exe",
    "explorer.exe": "explorer.exe",
}


@dataclass(frozen=True)
class Candidate:
    kind: str
    target: str


def _shortcuts(root, names, listdir):
    # Exact stems exclude similarly named uninstallers, helpers and URL files.
    pending = [(root, 0)]
    while pending:
        directory, depth = pending.pop()
        try:
            entries = sorted(listdir(directory), key=str.casefold)
        except OSError:
            continue
        for name in entries:
            if ntpath.basename(name) != name or name in (".", ".."):
                continue
            path = ntpath.join(directory, name)
            stem, ext = ntpath.splitext(name.casefold())
            if ext == ".lnk":
                if stem in names:
                    yield Candidate("shortcut", path)
            elif depth < 32 and ext not in (".url", ".exe", ".ini"):
                pending.append((path, depth + 1))


def resolve_launch(key, query=None, *, platform, environ, exists, listdir):
    """Yield candidates lazily so a successful protocol never scans the disk."""
    spec = APPS[key]
    if query is not None:
        yield Candidate("web", spec.search_url(query))
        return
    if platform == "win32":
        if spec.protocol:
            yield Candidate("protocol", spec.protocol)
        env = {k.upper(): v for k, v in environ.items()}
        local = env.get("LOCALAPPDATA")
        roots = (env.get("PROGRAMFILES"), env.get("PROGRAMFILES(X86)"),
                 local and ntpath.join(local, "Programs"), local, env.get("APPDATA"))
        for root in dict.fromkeys(filter(None, roots)):
            for rel in spec.paths:
                path = ntpath.normpath(ntpath.join(root, rel))
                if exists(path):
                    yield Candidate("exe", path)
        system_root = env.get("SYSTEMROOT") or env.get("WINDIR")
        for exe in spec.exes:
            relative = _SYSTEM_EXES.get(exe.casefold())
            if system_root and relative:
                yield Candidate("exe", ntpath.join(system_root, relative))
            else:
                yield Candidate("exe", exe)
        if spec.shortcuts:
            names = {name.casefold() for name in spec.shortcuts}
            for root in (env.get("APPDATA"), env.get("PROGRAMDATA", r"C:\ProgramData")):
                if root:
                    menu = ntpath.join(root, r"Microsoft\Windows\Start Menu\Programs")
                    yield from _shortcuts(menu, names, listdir)
    if spec.web:
        yield Candidate("web", spec.web)
