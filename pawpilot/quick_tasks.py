"""The GUI binds these registry keys directly. No text parsing or agent run."""
from .apps import APPS

QUICK_TASKS = (
    "bilibili", "youtube", "github", "x", "chatgpt", "wechat",
    "steam", "vscode", "notepad", "calculator", "explorer", "settings",
)


def quick_tasks(lang):
    return [(APPS[key].label(lang), key) for key in QUICK_TASKS]
