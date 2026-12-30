"""Runtime configuration. Defaults are safe: confirm risky actions, no auto-run."""
from __future__ import annotations

import os
from dataclasses import dataclass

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
    max_image_width: int = 1280
    countdown: float = 3.0  # seconds to abort (Ctrl+C) before first action
    stop_file: str | None = None  # if this file appears, stop before next action
    save_screenshots: str | None = None  # directory; off by default (privacy)

    def validate(self) -> "Config":
        if self.confirm_mode not in CONFIRM_MODES:
            raise ValueError(f"confirm_mode must be one of {CONFIRM_MODES}")
        if self.max_steps < 1:
            raise ValueError("max_steps must be >= 1")
        if self.timeout <= 0:
            raise ValueError("timeout must be > 0")
        if self.max_image_width < 320:
            raise ValueError("max_image_width must be >= 320")
        if not self.model.strip():
            raise ValueError("model must not be empty")
        self.ollama_url = self.ollama_url.rstrip("/")
        return self

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            model=os.environ.get("PAWPILOT_MODEL", DEFAULT_MODEL),
            ollama_url=os.environ.get("PAWPILOT_OLLAMA_URL", DEFAULT_OLLAMA_URL),
        ).validate()
