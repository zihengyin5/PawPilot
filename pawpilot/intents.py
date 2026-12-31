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
    r"^(?:(?:请|麻烦|帮我|给我|先|please\b|can you\b|まず)\s*)*"
    r"(?:打开|启动|开启|開く|起動(?:して|する)?|(?:open|launch|start|run)\b)\s*"
    r"(?:(?:the|a|an|windows|microsoft)\s+|一下\s*)*", re.I)
_JAPANESE = re.compile(
    r"^\s*を?\s*(?:開(?:いて|く|きます|き)|起動(?:して|する|します|し)?)"
    r"(?:ください|下さい|くれ|ほしい)?")
_CONNECTOR = re.compile(
    r"^(?:[\s,，、。;；]+|(?:and(?:\s+then)?|then)\b|并且|并|然后|再|接着|后(?=搜索|搜|查找)|そして|それから)*",
    re.I)
_SEARCH = re.compile(
    r"^(?:search(?:\s+for)?\b|look\s+up\b|搜索(?:一下)?|搜一下|搜|查找|検索(?:して)?)"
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


def parse_intent(goal: str) -> Intent | None:
    text = goal.strip()
    prefix = _PREFIX.match(text)
    obj = (text[prefix.end():] if prefix else text).lstrip('"\'“「『')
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
        if re.fullmatch(r"(?:please|一下|ください|下さい)?[.!！。]*", rest, re.I):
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
    match = _BANNED.match(obj)
    return bool(match and (prefix or _JAPANESE.match(obj[match.end():].lstrip('"\'”」』'))))


def detect_app(goal: str) -> str | None:
    intent = parse_intent(goal)
    return intent.app.token if intent else None
