"""Recognize launch requests at the start of a goal, preserving user payloads."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .actions import Action
from .apps import APPS, AppSpec

_BY_NAME = {name.lower(): spec for spec in APPS.values() for name in spec.names}
APP_LAUNCH = {name: spec.token for name, spec in _BY_NAME.items()}
_NAMES = sorted(_BY_NAME, key=len, reverse=True)
_PREFIX = re.compile(
    r"^(?:(?:我想让你|我想|能不能|可不可以|可以|你能|请你|麻烦你|请|麻烦|帮我|给我|先|please\b|can you\b|まず)\s*)*"
    r"(?:打开|启动|开启|開く|起動(?:して|する)?|(?:open|launch|start|run)\b)\s*"
    r"(?:(?:the|a|an|windows|microsoft)\s+|一下\s*)*", re.I)
# Distinct products that merely share a registered app's name as a prefix.
# Opening QQ for "QQ音乐" (or WeChat for "微信读书") is the wrong app, so
# these fall through to vision, which can click the real icon.
_DIFFERENT_APP = (
    "qq音乐", "qq浏览器", "qq邮箱", "qq游戏", "微信读书", "微信支付",
    "微信小游戏", "哔哩哔哩漫画", "bilibili漫画", "youtube music",
    "油管音乐", "google地图", "google maps", "google翻译",
    "google translate", "谷歌地图", "谷歌翻译",
)
# "打开Windows设置": the qualifier sticks to a CJK app name with no space.
_QUALIFIER = re.compile(r"^(?:windows|microsoft)\s*(?=[぀-ヿ一-鿿])", re.I)
_SEARCH_NAMES = sorted(
    ((name, spec) for name, spec in _BY_NAME.items() if spec.search),
    key=lambda pair: len(pair[0]), reverse=True)
_JAPANESE = re.compile(
    r"^\s*を?\s*(?:開(?:いて|く|きます|き)|起動(?:して|する|します|し)?)"
    r"(?:ください|下さい|くれ|ほしい)?")
_CONNECTOR = re.compile(
    r"^(?:[\s,，、。;；]+|(?:and(?:\s+then)?|then)\b|并且|并|然后|再|接着|后(?=搜索|搜|查找)|そして|それから)*",
    re.I)
_SEARCH = re.compile(
    r"^(?:search(?:\s+for)?\b|look\s+up\b|搜索(?:一下)?|搜一下|搜(?!索)|查找|検索(?:して)?)"
    r"\s*[:：]?\s*", re.I)
_JA_SEARCH = re.compile(r"^(.+?)\s*を検索(?:して(?:ください)?|する|します)?[。！!]*$", re.S)
_BANNED = re.compile(r"^(?:regedit(?:\.exe)?\b|registry editor\b|注册表(?:编辑器)?|レジストリ(?:エディタ[ー]?)?)", re.I)


@dataclass(frozen=True)
class Intent:
    app: AppSpec
    remainder: str = ""
    query: str | None = None

    def action(self) -> Action:
        return Action("launch", text=self.app.token, extra={"query": self.query})


def _search_payload(text):
    """Only split a trailing instruction outside a delimited query."""
    text = text.strip()
    for left, right in (('"', '"'), ("'", "'"), ("“", "”"), ("「", "」"), ("『", "』")):
        if text.startswith(left) and right in text[1:]:
            end = text.index(right, 1)
            tail = text[end + 1:]
            separator = _CONNECTOR.match(tail)[0]
            if not tail or separator.strip():
                return text[1:end], tail[len(separator):].strip()
    return text, ""


def _search_first(text: str) -> Intent | None:
    """Search phrasings without an open verb: 在B站搜索X / 用谷歌搜X /
    B站搜索X / YouTubeで猫を検索して / search YouTube for cats.

    Only apps with a direct search URL qualify, so in-app searches such as
    在微信里搜索联系人 still go to vision instead of a web page.
    """
    for name, spec in _SEARCH_NAMES:
        quoted = re.escape(name)
        patterns = (
            r"^(?:在|去|用)\s*" + quoted +
            r"\s*(?:里面|里|上|中)?\s*(?:搜索(?:一下)?|搜一下|搜(?!索)|查找)\s*[:：]?\s*(.+)$",
            r"^" + quoted +
            r"(?:\s*(?:搜索(?:一下)?|搜一下|搜(?!索)|查找)|\s+search(?:\s+for)?\b)"
            r"\s*[:：]?\s*(.+)$",
            r"^" + quoted + r"\s*で\s*(.+?)\s*を検索"
            r"(?:して(?:ください)?|する|します)?[。！!]*$",
            r"^search\s+(?:on\s+)?" + quoted + r"\s+for\s+(.+)$",
        )
        for pattern in patterns:
            match = re.match(pattern, text, re.I | re.S)
            if not match:
                continue
            query, follow_up = _search_payload(match[1])
            if query.strip():
                return Intent(spec, remainder=follow_up, query=query)
    return None


def parse_intent(goal: str) -> Intent | None:
    text = goal.strip()
    if intent := _search_first(text):
        return intent
    prefix = _PREFIX.match(text)
    obj = (text[prefix.end():] if prefix else text).lstrip('"\'“「『')
    obj = _QUALIFIER.sub("", obj)
    if obj.lower().startswith(_DIFFERENT_APP):
        return None
    lower = obj.lower()
    for name in _NAMES:
        if not lower.startswith(name):
            continue
        tail = obj[len(name):]
        if re.match(r"\.exe(?![a-z0-9_.])", tail, re.I):
            tail = tail[4:]
        if re.match(r"[a-z0-9_+/-]|[:\\]|\.[a-z0-9]|管理器|文件夹", tail, re.I):
            continue
        # "Google Search" alone names the app. With a payload, "search"
        # belongs to the task and must not be consumed by the longer alias.
        if name in ("google search", "谷歌搜索") and tail.strip() and prefix:
            continue
        tail = tail.lstrip('"\'”」』').strip()
        if not prefix:
            match = _JAPANESE.match(tail)
            if not match:
                continue
            tail = tail[match.end():]
        rest = tail[_CONNECTOR.match(tail).end():].strip()
        spec = _BY_NAME[name]
        if re.fullmatch(r"(?:please|一下|ください|下さい|吗|么|吧)*[.!！。]*", rest, re.I):
            return Intent(spec)
        if spec.search:
            if match := _JA_SEARCH.match(rest):
                payload = match[1]
            elif match := _SEARCH.match(rest):
                payload = rest[match.end():]
            else:
                payload = ""
            query, follow_up = _search_payload(payload)
            if query.strip():
                return Intent(spec, remainder=follow_up, query=query)
        return Intent(spec, remainder=rest)
    return None


def banned_launch(goal: str) -> bool:
    text = goal.strip()
    prefix = _PREFIX.match(text)
    obj = (text[prefix.end():] if prefix else text).lstrip('"\'“「『')
    obj = _QUALIFIER.sub("", obj)
    match = _BANNED.match(obj)
    return bool(match and (prefix or _JAPANESE.match(obj[match.end():].lstrip('"\'”」』'))))


def detect_app(goal: str) -> str | None:
    intent = parse_intent(goal)
    return intent.app.token if intent else None
