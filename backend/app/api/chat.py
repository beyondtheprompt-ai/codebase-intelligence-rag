"""Roadmap 1.9 - the chat endpoint.

Retrieve, build evidence, generate, resolve citations. The ordering matters and
is the whole design: search runs first and the model only ever sees what search
found. The LLM is not the search engine (spec 21).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.connection import get_session
from app.database.models import IngestionStatus, Repository
from app.generation.base import LLMError
from app.generation.context_builder import build_context
from app.generation.ollama_provider import get_llm_provider
from app.generation.prompt_builder import (
    SYSTEM_PROMPT,
    build_prompt,
    display_citations,
    resolve_citations,
)
from app.retrieval.hybrid_search import search as hybrid_search
from app.schemas import ChatCitation, ChatRequest, ChatResponse

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/repositories", tags=["chat"])

_NO_EVIDENCE = (
    "I could not find relevant indexed code for that question. This does not "
    "establish that the repository lacks such code. Try naming a specific "
    "file, function, or class you are interested in."
)


@router.post("/{repository_id}/chat", response_model=ChatResponse)
def chat(
    repository_id: str,
    payload: ChatRequest,
    session: Session = Depends(get_session),
) -> ChatResponse:
    """Answer a question about one repository, with citations."""
    repository = session.get(Repository, repository_id)
    if repository is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No repository {repository_id!r}.")
    if repository.status != IngestionStatus.READY.value:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Repository is {repository.status}. Ingest it before asking questions.",
        )

    llm = get_llm_provider()

    # 1. Retrieve. Always repository-scoped.
    results = hybrid_search(
        payload.question,
        repository_id=repository_id,
        limit=payload.top_k or settings.top_k,
    )
    if not results:
        return ChatResponse(
            answer=_NO_EVIDENCE,
            citations=[],
            repository_id=repository_id,
            model=llm.model_name,
            sources_considered=0,
        )

    # 2. Build structured evidence, preserving source ids for citation mapping.
    context = build_context(payload.question, repository.name, results)

    # 3. Generate.
    try:
        answer = llm.generate(build_prompt(context), system=SYSTEM_PROMPT)
    except LLMError as exc:
        logger.error("Generation failed for %s: %s", repository_id, exc)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc

    # 4. Remove invented markers from the answer, then resolve the surviving sources.
    answer = display_citations(answer, context)
    citations = resolve_citations(answer, context)

    return ChatResponse(
        answer=answer,
        citations=[ChatCitation(**citation) for citation in citations],
        repository_id=repository_id,
        model=llm.model_name,
        sources_considered=len(context.sources),
        context_truncated=context.truncated,
    )
