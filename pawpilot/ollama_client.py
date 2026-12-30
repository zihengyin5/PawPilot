"""Talk to a local Ollama model. Nothing leaves the machine.

Only 127.0.0.1 by default; if you point PAWPILOT_OLLAMA_URL elsewhere you are
choosing to send screenshots there — PawPilot prints the URL at startup.
"""
from __future__ import annotations

import base64
import copy
import io

import requests

from .config import DEFAULT_OLLAMA_URL

OLLAMA = DEFAULT_OLLAMA_URL  # kept for backwards compatibility


class OllamaError(RuntimeError):
    pass


class OllamaNotRunning(OllamaError):
    pass


class ModelNotFound(OllamaError):
    pass


class OllamaClient:
    def __init__(self, base_url: str = DEFAULT_OLLAMA_URL, timeout: float = 300.0,
                 session=None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()

    def _get(self, path: str, timeout: float = 10.0):
        try:
            r = self.session.get(f"{self.base_url}{path}", timeout=timeout)
        except requests.ConnectionError as e:
            raise OllamaNotRunning(
                f"Cannot reach Ollama at {self.base_url}. "
                "Is it running? Start it with `ollama serve` "
                "(or open the Ollama app), then retry."
            ) from e
        except requests.RequestException as e:
            raise OllamaError(f"Ollama request failed: {e}") from e
        if r.status_code != 200:
            raise OllamaError(f"Ollama {path} returned HTTP {r.status_code}: {r.text[:200]}")
        return r.json()

    def list_models(self) -> list[str]:
        data = self._get("/api/tags")
        return [m.get("name", "") for m in data.get("models", []) if m.get("name")]

    def check(self, model: str) -> list[str]:
        """Verify Ollama is up and the model is pulled. Returns installed models."""
        models = self.list_models()
        if model in models or f"{model}:latest" in models:
            return models
        if ":" not in model and model in {m.split(":")[0] for m in models}:
            return models
        raise ModelNotFound(
            f"Model {model!r} is not installed in Ollama. "
            f"Pull it first:  ollama pull {model}\n"
            f"Installed models: {', '.join(models) or '(none)'}"
        )

    def chat(self, model: str, messages: list, image=None) -> str:
        msgs = copy.deepcopy(messages)
        if image is not None:
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            msgs[-1]["images"] = [base64.b64encode(buf.getvalue()).decode()]
        try:
            r = self.session.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": model,
                    "messages": msgs,
                    "stream": False,
                    "format": "json",
                    "options": {"temperature": 0.1},
                },
                timeout=self.timeout,
            )
        except requests.ConnectionError as e:
            raise OllamaNotRunning(
                f"Cannot reach Ollama at {self.base_url}. Is it still running?"
            ) from e
        except requests.Timeout as e:
            raise OllamaError(
                f"Ollama did not answer within {self.timeout:g}s. "
                "The model may be too big for this machine; try a smaller one."
            ) from e
        except requests.RequestException as e:
            raise OllamaError(f"Ollama request failed: {e}") from e
        if r.status_code == 404:
            raise ModelNotFound(
                f"Model {model!r} not found. Pull it first:  ollama pull {model}"
            )
        if r.status_code != 200:
            raise OllamaError(f"Ollama returned HTTP {r.status_code}: {r.text[:300]}")
        try:
            return r.json()["message"]["content"]
        except (ValueError, KeyError, TypeError) as e:
            raise OllamaError(f"Unexpected Ollama response: {r.text[:300]}") from e


def chat(model: str, messages: list, image=None, base_url: str = DEFAULT_OLLAMA_URL) -> str:
    """Backwards-compatible one-shot helper."""
    return OllamaClient(base_url).chat(model, messages, image=image)
