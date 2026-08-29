"""Roadmap 1.8 - local Ollama LLM provider.

The only module in the codebase allowed to import ollama.

Ollama runs natively on the host (not in Docker) and is the one component that
uses the GPU: qwen2.5-coder:7b at Q4 is roughly 4.7 GB against ~6 GB of VRAM.
That is why embeddings and reranking are pinned to CPU elsewhere - if they took
GPU memory, the LLM would be evicted and every answer would pay the ~40s reload.
"""

from __future__ import annotations

import logging
from functools import lru_cache

import ollama

from app.config import get_settings
from app.generation.base import LLMError, LLMProvider

logger = logging.getLogger(__name__)
settings = get_settings()


class OllamaProvider(LLMProvider):
    def __init__(
        self,
        model: str | None = None,
        *,
        host: str | None = None,
        temperature: float | None = None,
        context_tokens: int | None = None,
        timeout_seconds: int | None = None,
    ) -> None:
        self._model = model or settings.llm_model
        self._host = host or settings.ollama_host
        self._temperature = (
            settings.llm_temperature if temperature is None else temperature
        )
        self._context_tokens = context_tokens or settings.llm_context_tokens
        self._timeout = timeout_seconds or settings.llm_timeout_seconds
        # Generous timeout: a cold model spends ~40s loading before it emits a
        # single token, and that is a normal first request rather than a fault.
        self._client = ollama.Client(host=self._host, timeout=self._timeout)

    @property
    def model_name(self) -> str:
        return self._model

    def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        options: dict[str, object] = {
            "temperature": self._temperature if temperature is None else temperature,
            "num_ctx": self._context_tokens,
        }
        if max_tokens is not None:
            options["num_predict"] = max_tokens

        try:
            response = self._client.chat(
                model=self._model, messages=messages, options=options
            )
        except ollama.ResponseError as exc:
            if "not found" in str(exc).lower():
                raise LLMError(
                    f"Model {self._model!r} is not pulled. Run: ollama pull {self._model}"
                ) from exc
            raise LLMError(f"Ollama rejected the request: {exc}") from exc
        except Exception as exc:  # noqa: BLE001 - connection errors, timeouts
            raise LLMError(
                f"Ollama at {self._host} is unreachable or timed out: {exc}"
            ) from exc

        return (response.get("message", {}) or {}).get("content", "").strip()

    def warm(self) -> None:
        """Page the model into VRAM so the first real question does not wait."""
        try:
            self._client.chat(
                model=self._model,
                messages=[{"role": "user", "content": "ok"}],
                options={"num_predict": 1},
            )
        except Exception as exc:  # noqa: BLE001 - warming is best effort
            logger.warning("Could not warm %s: %s", self._model, exc)

    def is_available(self) -> bool:
        """True when Ollama answers and the configured model is pulled."""
        try:
            listed = self._client.list().get("models", [])
        except Exception:  # noqa: BLE001 - service down
            return False
        # Ollama reports names with the tag, e.g. "qwen2.5-coder:7b".
        names = {entry.get("model") or entry.get("name") for entry in listed}
        if self._model in names:
            return True
        # Tolerate an untagged config value matching a tagged install.
        return any(
            name and name.split(":")[0] == self._model.split(":")[0] for name in names
        )


@lru_cache
def get_llm_provider() -> LLMProvider:
    """Shared provider instance. Import this rather than constructing directly."""
    return OllamaProvider()
