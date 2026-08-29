"""Roadmap 1.8 - the LLM contract.

Nothing outside app/generation may import an LLM SDK (CLAUDE.md provider
abstraction rule).

Worth restating here because this is the module most likely to be misused: the
LLM is not the search engine (spec 21). Retrieval and the graph find the
evidence; this layer only explains what was found. Anything that looks like
asking the model to recall repository facts from memory belongs somewhere else.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class LLMError(RuntimeError):
    """Generation failed - model missing, service down, or timed out."""


class LLMProvider(ABC):
    """Turns a prompt plus evidence into prose."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Recorded on answers so results stay attributable to a model."""

    @abstractmethod
    def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        """Return the completion text. Raises LLMError on failure."""

    def warm(self) -> None:
        """Load the model ahead of first use. Optional; default does nothing."""
        return None

    def is_available(self) -> bool:
        """Whether the backing service is reachable and the model present."""
        return True
