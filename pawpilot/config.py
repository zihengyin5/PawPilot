"""Runtime configuration. Defaults are safe: confirm risky actions, no auto-run."""
from __future__ import annotations

import os
from dataclasses import dataclass

from .i18n import detect_language, t

DEFAULT_MODEL = "qwen2.5vl:7b"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
CONFIRM_MODES = ("always", "risky", "never")


@dataclass
class Config:
    model: str = DEFAULT_MODEL
    ollama_url: str = DEFAULT_OLLAMA_URL
    max_steps: int = 50
    confirm_mode: str = "risky"  # always | risky | never (--yes)
    dry_run: bool = False
    timeout: float = 300.0
    max_image_width: int = 1600  # bigger screenshot = bigger icons for the model
    grid: bool = True  # labelled 0-1000 grid overlay on screenshots
    verify_clicks: bool = True  # zoom-crop second-pass check before clicking
    max_repeat_clicks: int = 2  # clicks on same target before forcing a switch
    countdown: float = 3.0  # seconds to abort (Ctrl+C) before first action
    stop_file: str | None = None  # if this file appears, stop before next action
    save_screenshots: str | None = None  # directory; off by default (privacy)

    lang: str = "en"

    def validate(self) -> "Config":
        invalid = t("invalid", self.lang)
        if self.confirm_mode not in CONFIRM_MODES:
            raise ValueError(f"{invalid} — confirm_mode ∈ {CONFIRM_MODES}")
        if self.max_steps < 1:
            raise ValueError(f"{invalid} — max_steps >= 1")
        if self.timeout <= 0:
            raise ValueError(f"{invalid} — timeout > 0")
        if self.max_image_width < 320:
            raise ValueError(f"{invalid} — max_image_width >= 320")
        if self.max_repeat_clicks < 1:
            raise ValueError(f"{invalid} — max_repeat_clicks >= 1")
        if not self.model.strip():
            raise ValueError(t("bad_model", self.lang))
        self.ollama_url = self.ollama_url.rstrip("/")
        return self

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            lang=detect_language(),
            model=(os.environ.get("PAWPILOT_MODEL") or "").strip() or DEFAULT_MODEL,
            ollama_url=os.environ.get("PAWPILOT_OLLAMA_URL", DEFAULT_OLLAMA_URL),
        ).validate()
