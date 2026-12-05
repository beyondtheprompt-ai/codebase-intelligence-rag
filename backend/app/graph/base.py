"""Provider-neutral contract for the repository-scoped code graph."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from uuid import NAMESPACE_URL, uuid5


class NodeKind(StrEnum):
    FILE = "File"
    CLASS = "Class"
    INTERFACE = "Interface"
    ENUM = "Enum"
    FUNCTION = "Function"
    METHOD = "Method"
    MODULE = "Module"
    TEST = "Test"


class EdgeKind(StrEnum):
    CONTAINS = "CONTAINS"
    DEFINES = "DEFINES"
    IMPORTS = "IMPORTS"
    CALLS = "CALLS"
    TESTS = "TESTS"


class Direction(StrEnum):
    OUTGOING = "outgoing"
    INCOMING = "incoming"


@dataclass(frozen=True, slots=True)
class Node:
    id: str
    kind: NodeKind
    name: str
    file_path: str
    start_line: int | None = None
    end_line: int | None = None
    language: str | None = None

    @staticmethod
    def stable_id(*, repository_id: str, file_path: str, symbol: str = "") -> str:
        # Length prefixes prevent boundaries from colliding when names contain punctuation.
        parts = (repository_id, file_path, symbol)
        return str(
            uuid5(
                NAMESPACE_URL,
                "concordance:graph:" + "".join(f"{len(part)}:{part}" for part in parts),
            )
        )


@dataclass(frozen=True, slots=True)
class Edge:
    source_id: str
    target_id: str
    kind: EdgeKind
    confidence: float
    resolution: str | None = None

    def __post_init__(self) -> None:
        if not 0 <= self.confidence <= 1:
            raise ValueError("edge confidence must be between 0 and 1")


class GraphStore(ABC):
    """Store directed, sourced relationships in one repository at a time."""

    @abstractmethod
    def replace_graph(
        self, *, repository_id: str, nodes: Sequence[Node], edges: Sequence[Edge]
    ) -> None:
        """Replace the snapshot within the caller’s transaction, dropping stale nodes."""

    @abstractmethod
    def find_nodes(self, *, repository_id: str, name: str) -> list[Node]:
        """Find exact qualified symbol names or file paths, ordered by path and ID."""

    @abstractmethod
    def edges_for(
        self,
        *,
        repository_id: str,
        node_id: str,
        direction: Direction,
        edge_kind: EdgeKind | None = None,
    ) -> list[Edge]:
        """Read adjacent edges with their confidence and provenance."""

    @abstractmethod
    def traverse(
        self,
        *,
        repository_id: str,
        start_id: str,
        direction: Direction,
        edge_kind: EdgeKind | None = None,
        max_depth: int | None = None,
        max_nodes: int | None = None,
    ) -> list[Node]:
        """Return distinct reachable nodes, nearest first; do not return the root."""
