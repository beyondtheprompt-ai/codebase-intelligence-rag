"""Central configuration.

Every tunable in the system lives here so provider swaps and retrieval tuning are
config changes, not code changes. Override any field via environment variable or a
`.env` file at the project root (see `.env.example`).
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> backend/app -> backend -> <project root>
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- Paths -------------------------------------------------------------
    # All runtime state lives under data/ which is gitignored.
    data_dir: Path = PROJECT_ROOT / "data"

    @property
    def repos_dir(self) -> Path:
        """Where repositories under analysis are cloned."""
        return self.data_dir / "repos"

    @property
    def qdrant_path(self) -> Path:
        """Embedded Qdrant storage (Phases 0-4). Ignored once qdrant_url is set."""
        return self.data_dir / "qdrant"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{(self.data_dir / 'app.db').as_posix()}"

    # ---- Vector store ------------------------------------------------------
    # Leave qdrant_url unset to use embedded local mode (no server needed).
    # Phase 5 sets it to e.g. http://localhost:6333 with zero other changes.
    qdrant_url: str | None = None
    qdrant_collection: str = "code_chunks"

    # ---- Embeddings --------------------------------------------------------
    # Changing the model is a re-embed migration, not a config flip: the
    # dimension is recorded on the collection at creation time.
    #
    # NOTE: jinaai/jina-embeddings-v2-base-code (the code-specific first choice)
    # is currently unusable - its custom remote code imports
    # `find_pruneable_heads_and_indices`, removed in transformers 5.x. bge-base
    # is a standard BERT retriever needing no remote code, same 768 dimensions,
    # and its 512-token limit lines up with max_chunk_tokens below. Phase 9's
    # evaluation harness is the right place to measure whether a code-specific
    # model is actually worth the dependency pain.
    embedding_model: str = "BAAI/bge-base-en-v1.5"
    embedding_dimension: int = 768
    embedding_device: str = "cpu"  # GPU VRAM is reserved for Ollama
    embedding_batch_size: int = 16
    # trust_remote_code executes model-author code from the Hugging Face hub.
    # Off by default; opt in per-model only when you have read that code.
    embedding_trust_remote_code: bool = False
    # BGE retrieval models expect an instruction prefix on the QUERY side only;
    # passages are embedded bare. Set to "" when swapping to a model that does not
    # want one, otherwise retrieval quality quietly degrades.
    embedding_query_prefix: str = "Represent this sentence for searching relevant passages: "

    # ---- LLM ---------------------------------------------------------------
    ollama_host: str = "http://localhost:11434"
    llm_model: str = "qwen2.5-coder:7b"
    llm_temperature: float = 0.1  # low: this is an evidence-grounded task
    llm_context_tokens: int = 8192
    # A cold first request pages ~4.7 GB into VRAM (~40s measured on this box).
    # Ollama evicts the model after roughly 5 minutes idle, so that cost recurs.
    # Phase 1 should warm the model at startup rather than make the first user
    # question pay for it.
    llm_timeout_seconds: int = 300

    # ---- Reranker (Phase 4) ------------------------------------------------
    #: OFF by default, on measured evidence rather than on principle.
    #: scripts/rerank_benchmark.py over 15 hand-verified questions on
    #: psf/requests:
    #:
    #:     config                      Hit@1   Recall@8   MRR     latency
    #:     off (hybrid only)            6/15     14/15    0.532      79ms
    #:     bge-reranker-base @256       6/15     12/15    0.519    5,127ms
    #:     bge-reranker-base @512       6/15     13/15    0.558    7,097ms
    #:
    #: Hit@1 never moves, Recall@8 drops, and MRR's +0.025 at 512 is within
    #: noise at n=15 - while the cost is unambiguous at ~90x. Note this measured
    #: reranking of candidates hybrid retrieval had ALREADY ranked well, where
    #: there was little left to win. Phase 6.3 feeds it graph-expanded nodes that
    #: carry no retrieval score at all; that is a different job and deserves its
    #: own measurement before this flag is judged for good.
    reranker_enabled: bool = False
    #: NOT bge-reranker-v2-m3, which CLAUDE.md originally pinned. Measured over
    #: 40 real chunks: v2-m3 takes 22.4s at 512 tokens and 13.7s at 256;
    #: bge-reranker-base takes 5.9s and 3.7s. The GPU is reserved for Ollama, so
    #: reranking is CPU-bound and v2-m3 is unaffordable per query. CLAUDE.md
    #: anticipated this fallback - for VRAM rather than latency, but the
    #: conclusion is the same.
    reranker_model: str = "BAAI/bge-reranker-base"
    reranker_device: str = "cpu"
    reranker_batch_size: int = 16
    #: Tokens per (query, chunk) pair. 512, not the 256 that was tried for
    #: speed: truncating chunks mid-body measurably hurt ranking (MRR 0.519 vs
    #: 0.558). If the stage is off by default, its default should be the good one.
    reranker_max_length: int = 512
    # Two caveats when enabling this. get_reranker() is lru_cache'd, so the flag
    # is read once per process and cannot be flipped at runtime. And the first
    # call downloads ~1.1 GB - warm it at startup rather than inside a request.

    # ---- Retrieval ---------------------------------------------------------
    candidate_k: int = 40  # candidates fetched before reranking (spec: 20-50)
    top_k: int = 8  # chunks that reach the LLM (spec: 5-10)
    dense_weight: float = 0.6
    sparse_weight: float = 0.4
    #: "rrf" fuses by rank inside Qdrant and ignores the weights above;
    #: "weighted" normalises each score list and blends them using the weights.
    fusion_strategy: str = "rrf"
    hybrid_enabled: bool = True
    #: Let a chunk that *defines* a name the user typed outrank one that merely
    #: mentions it. Configurable so Phase 9 can measure what it is worth.
    exact_symbol_priority: bool = True

    # ---- Sparse / BM25 (Phase 3) -------------------------------------------
    bm25_k1: float = 1.2
    bm25_b: float = 0.75
    #: Fixed reference length for BM25 normalisation, in tokens. This is the
    #: measured mean over the 991 semantic chunks of psf/requests (median 48,
    #: p90 179 - symbol chunks are short and long-tailed). See sparse_encoder
    #: for why it is a constant rather than a per-corpus statistic.
    bm25_average_length: float = 72.0
    #: Extra term-frequency credit given to a chunk's own symbol name. Without
    #: it, the chunk that *defines* authenticate_user and the one that merely
    #: *calls* it score alike - and the caller often wins on being shorter.
    bm25_symbol_boost: float = 4.0

    # ---- Graph expansion (Phase 6) ----------------------------------------
    graph_max_depth: int = 2
    graph_max_nodes: int = 20
    graph_enabled: bool = False  # flipped on in Phase 6

    # ---- Chunking ----------------------------------------------------------
    max_chunk_tokens: int = 512  # oversized symbols are sub-split above this
    # Naive line-window sizing (Phase 1 only; Phase 2 chunks by symbol instead).
    chunk_max_lines: int = 40
    chunk_overlap_lines: int = 10

    # ---- Ingestion safety limits (spec 35) --------------------------------
    max_repo_size_mb: int = 500
    max_file_size_kb: int = 512
    max_files: int = 5000
    ingestion_timeout_seconds: int = 1800
    clone_depth: int = 1

    def ensure_dirs(self) -> None:
        """Create runtime directories. Safe to call repeatedly."""
        for path in (self.data_dir, self.repos_dir, self.qdrant_path):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    """Cached accessor — import this, not the class."""
    return Settings()
