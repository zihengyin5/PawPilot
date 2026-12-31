"""Talk to Ollama over loopback, without environment proxies or redirects."""
from __future__ import annotations

import base64
import copy
import io
from urllib.parse import urlsplit

import requests

from .config import DEFAULT_OLLAMA_URL
from .i18n import t

OLLAMA = DEFAULT_OLLAMA_URL  # kept for backwards compatibility


class OllamaError(RuntimeError):
    pass


class OllamaNotRunning(OllamaError):
    pass


class ModelNotFound(OllamaError):
    pass


class OllamaClient:
    def __init__(self, base_url: str = DEFAULT_OLLAMA_URL, timeout: float = 300.0,
                 session=None, lang="en"):
        url = urlsplit(base_url)
        if (url.scheme not in ("http", "https")
                or url.hostname not in ("localhost", "127.0.0.1", "::1")
                or url.username is not None or url.query or url.fragment):
            raise OllamaError(t("local_only", lang))
        host = "[::1]" if url.hostname == "::1" else "127.0.0.1"
        port = f":{url.port}" if url.port else ""
        self.base_url = f"{url.scheme}://{host}{port}{url.path.rstrip('/')}"
        self.lang = lang
        self.timeout = timeout
        self.session = session if session is not None else requests.Session()
        if session is None:
            self.session.trust_env = False

    def _get(self, path: str, timeout: float = 10.0):
        try:
            r = self.session.get(f"{self.base_url}{path}", timeout=timeout, allow_redirects=False)
        except requests.ConnectionError as e:
            raise OllamaNotRunning(t("ollama_down", self.lang, url=self.base_url)) from e
        except requests.RequestException as e:
            raise OllamaError(f"{t('ollama_error', self.lang)} — {e}") from e
        if r.status_code != 200:
            raise OllamaError(f"{t('ollama_error', self.lang)} {path} HTTP {r.status_code} — {r.text[:200]}")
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
            t("model_missing", self.lang, model=model) + "\n"
            + t("models", self.lang, n=len(models)) + "  " + ", ".join(models)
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
                timeout=self.timeout, allow_redirects=False,
            )
        except requests.ConnectionError as e:
            raise OllamaNotRunning(t("ollama_down", self.lang, url=self.base_url)) from e
        except requests.Timeout as e:
            raise OllamaError(t("model_timeout", self.lang, n=self.timeout)) from e
        except requests.RequestException as e:
            raise OllamaError(f"{t('ollama_error', self.lang)} — {e}") from e
        if r.status_code == 404:
            raise ModelNotFound(
                t("model_missing", self.lang, model=model)
            )
        if r.status_code != 200:
            raise OllamaError(f"{t('ollama_error', self.lang)} HTTP {r.status_code} — {r.text[:300]}")
        try:
            return r.json()["message"]["content"]
        except (ValueError, KeyError, TypeError) as e:
            raise OllamaError(f"{t('bad_response', self.lang)} — {r.text[:300]}") from e


def chat(model: str, messages: list, image=None, base_url: str = DEFAULT_OLLAMA_URL) -> str:
    """Backwards-compatible one-shot helper."""
    return OllamaClient(base_url).chat(model, messages, image=image)
