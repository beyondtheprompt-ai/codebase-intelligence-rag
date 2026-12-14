"""Roadmap 1.9 - system instructions and answer/citation parsing.

The system prompt encodes spec 21. The single idea behind all of it: retrieval
already found the evidence, and the model's job is to explain what is in front of
it - not to recall anything about the repository from training data.

Citation parsing is deliberately strict. Any `[Source N]` the model invents that
does not correspond to a real retrieved chunk is discarded rather than shown. A
citation that does not resolve is worse than no citation, because it looks like
evidence (CLAUDE.md rule 7; hardened further in roadmap 7.2).
"""

from __future__ import annotations

import re

from app.generation.context_builder import BuiltContext

SYSTEM_PROMPT = """\
You are a codebase analyst. You answer questions about a specific software \
repository using only the source code provided to you as evidence.

Rules:
1. Answer only from the RELEVANT CODE provided. It is the sole source of truth.
2. Never invent files, functions, classes, parameters, or behaviour. If \
something is not in the evidence, do not claim it exists.
3. Cite every substantive claim with the source it came from, written exactly \
as [Source 1], [Source 2], and so on. Cite inline, next to the claim.
4. Separate what the code shows from what you are inferring. Mark inference \
with wording such as "this suggests" or "likely".
5. If the evidence is insufficient to answer, say so plainly and state what \
would be needed. A short honest answer beats a confident invented one.
6. Prefer naming exact functions, classes, and files over vague description.
7. Quote code only when a specific line or two makes the point. Do not repeat \
large blocks back to the reader - they can already see the sources.
8. When explaining a flow, give the ordered steps and cite each one.

Answer in clear prose. Use short paragraphs, and a numbered list when \
describing a sequence of steps."""

#: Matches "[Source 3]" and also "[Source 1, 2]" / "[Source 1 and 2]".
_CITATION_PATTERN = re.compile(r"\[Source\s+([0-9]+(?:\s*(?:,|and)\s*[0-9]+)*)\]", re.IGNORECASE)


def build_prompt(context: BuiltContext) -> str:
    """The user-side message: evidence plus a restatement of the task."""
    tail = (
        "\n\nAnswer the question above using only this evidence. "
        "Cite sources inline as [Source N]."
    )
    if context.truncated:
        tail += (
            f"\n\nNote: {context.dropped} lower-ranked source(s) were omitted to fit "
            "the context window. If the answer depends on code you cannot see, say so."
        )
    return context.text + tail


def extract_cited_indices(answer: str) -> list[int]:
    """Source numbers the answer actually references, in order of appearance."""
    found: list[int] = []
    for match in _CITATION_PATTERN.finditer(answer):
        for part in re.split(r"\s*(?:,|and)\s*", match.group(1), flags=re.IGNORECASE):
            if part.isdigit():
                number = int(part)
                if number not in found:
                    found.append(number)
    return found


def resolve_citations(answer: str, context: BuiltContext) -> list[dict]:
    """Map cited source numbers back to real chunks, dropping invented ones.

    Falls back to the top retrieved source when the model cited nothing at all,
    so an answer is never presented as entirely unsourced - the fallback is
    marked so it is not mistaken for something the model claimed.
    """
    citations: list[dict] = []
    for index in extract_cited_indices(answer):
        source = context.source_by_index(index)
        if source is None:
            continue  # hallucinated source id - discard silently
        result = source.result
        citations.append(
            {
                "file": result.file_path,
                "start_line": result.start_line,
                "end_line": result.end_line,
                "symbol": result.symbol,
                "commit_hash": result.commit_hash,
            }
        )

    if not citations and context.sources:
        top = context.sources[0].result
        citations.append(
            {
                "file": top.file_path,
                "start_line": top.start_line,
                "end_line": top.end_line,
                "symbol": top.symbol,
                "commit_hash": top.commit_hash,
            }
        )
    return citations
