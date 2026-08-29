"""Roadmap 1.9 - assemble retrieved chunks into structured evidence.

Implements the spec 20 context format. The critical requirement is that source
IDs survive: the LLM cites `[Source 3]`, and that has to map back to an exact
chunk with a file path and line range, or citations become decoration rather
than evidence (CLAUDE.md rule 7).

Context is budgeted rather than unbounded. Overflowing the model's window would
silently drop whatever came last, which - because results arrive ranked - would
quietly discard the least relevant evidence with no record. Truncation here is
explicit and reported.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.config import get_settings
from app.retrieval.base import SearchResult

settings = get_settings()

#: Same rough heuristic the chunker uses.
CHARS_PER_TOKEN = 4

#: Fraction of the context window given to evidence. The rest holds the system
#: prompt, the question, and the answer the model still has to write.
_EVIDENCE_BUDGET_RATIO = 0.55


@dataclass(frozen=True)
class EvidenceSource:
    """One numbered source, as the LLM sees it and as citations resolve it."""

    index: int  # 1-based; this is the N in "[Source N]"
    result: SearchResult

    @property
    def header(self) -> str:
        lines = [
            f"[Source {self.index}]",
            f"File: {self.result.file_path}",
        ]
        if self.result.symbol:
            lines.append(f"Symbol: {self.result.symbol}")
        lines.append(f"Lines: {self.result.start_line}-{self.result.end_line}")
        return "\n".join(lines)

    def render(self) -> str:
        return f"{self.header}\n\n{self.result.content}\n"


@dataclass
class BuiltContext:
    """Evidence block plus the mapping needed to resolve citations."""

    text: str
    sources: list[EvidenceSource]
    truncated: bool = False
    dropped: int = 0

    def source_by_index(self, index: int) -> EvidenceSource | None:
        for source in self.sources:
            if source.index == index:
                return source
        return None


def evidence_budget_chars() -> int:
    return int(settings.llm_context_tokens * _EVIDENCE_BUDGET_RATIO * CHARS_PER_TOKEN)


def build_context(
    question: str,
    repository_name: str,
    results: list[SearchResult],
    *,
    max_chars: int | None = None,
) -> BuiltContext:
    """Render ranked results into the spec 20 evidence format.

    Results are consumed in rank order, so when the budget runs out it is the
    least relevant evidence that is dropped.
    """
    budget = max_chars if max_chars is not None else evidence_budget_chars()

    sources: list[EvidenceSource] = []
    rendered: list[str] = []
    used = 0
    dropped = 0

    for position, result in enumerate(results, start=1):
        source = EvidenceSource(index=len(sources) + 1, result=result)
        block = source.render()
        # Always admit the top result: an answer built on one oversized chunk
        # beats an answer built on nothing.
        if sources and used + len(block) > budget:
            dropped = len(results) - position + 1
            break
        sources.append(source)
        rendered.append(block)
        used += len(block)

    header = (
        f"REPOSITORY:\n{repository_name}\n\n"
        f"USER QUESTION:\n{question}\n\n"
        "RELEVANT CODE:\n"
    )
    body = "\n".join(rendered) if rendered else "(no matching code was retrieved)\n"

    return BuiltContext(
        text=header + "\n" + body,
        sources=sources,
        truncated=dropped > 0,
        dropped=dropped,
    )
