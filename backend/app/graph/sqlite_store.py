"""SQLite graph snapshots and bounded, deterministic reachability."""

from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, aliased

from app.database.models import GraphEdge, GraphNode, Repository
from app.graph.base import Direction, Edge, EdgeKind, GraphStore, Node, NodeKind


def _node(row: GraphNode) -> Node:
    return Node(
        row.id,
        NodeKind(row.node_type),
        row.name,
        row.file_path,
        row.start_line,
        row.end_line,
        row.language,
    )


class SqliteGraphStore(GraphStore):
    """Use an existing SQLAlchemy session; the caller owns the outer transaction."""

    def __init__(self, session: Session, *, max_depth: int, max_nodes: int) -> None:
        if max_depth < 0 or max_nodes < 1:
            raise ValueError("max_depth must be nonnegative and max_nodes positive")
        self._session = session
        self._max_depth = max_depth
        self._max_nodes = max_nodes

    def replace_graph(
        self, *, repository_id: str, nodes: Sequence[Node], edges: Sequence[Edge]
    ) -> None:
        ids = {node.id for node in nodes}
        if len(ids) != len(nodes):
            raise ValueError("duplicate graph node")
        keys = {(edge.source_id, edge.target_id, edge.kind) for edge in edges}
        if len(keys) != len(edges):
            raise ValueError("duplicate graph edge")
        if any(edge.source_id not in ids or edge.target_id not in ids for edge in edges):
            raise ValueError("both edge endpoints must belong to the replacement snapshot")
        if self._session.get(Repository, repository_id) is None:
            raise ValueError("unknown repository")

        # SQLite can commit a first SAVEPOINT when no physical BEGIN has happened
        # yet. Perform the snapshot replacement only in the caller's transaction
        # and roll it back there if a flush or later ingestion step fails.
        self._session.execute(delete(GraphEdge).where(GraphEdge.repository_id == repository_id))
        self._session.execute(delete(GraphNode).where(GraphNode.repository_id == repository_id))
        self._session.add_all(
            [
                GraphNode(
                    id=n.id,
                    repository_id=repository_id,
                    node_type=n.kind.value,
                    name=n.name,
                    file_path=n.file_path,
                    start_line=n.start_line,
                    end_line=n.end_line,
                    language=n.language,
                )
                for n in nodes
            ]
        )
        self._session.flush()
        self._session.add_all(
            [
                GraphEdge(
                    repository_id=repository_id,
                    source_id=e.source_id,
                    target_id=e.target_id,
                    edge_type=e.kind.value,
                    confidence=e.confidence,
                    resolution=e.resolution,
                )
                for e in edges
            ]
        )
        self._session.flush()

    def find_nodes(self, *, repository_id: str, name: str) -> list[Node]:
        return [
            _node(row)
            for row in self._session.scalars(
                select(GraphNode)
                .where(GraphNode.repository_id == repository_id, GraphNode.name == name)
                .order_by(GraphNode.file_path, GraphNode.id)
            )
        ]

    @staticmethod
    def _columns(direction: Direction):
        if direction == Direction.OUTGOING:
            return GraphEdge.source_id, GraphEdge.target_id
        if direction == Direction.INCOMING:
            return GraphEdge.target_id, GraphEdge.source_id
        raise ValueError("unknown traversal direction")

    def edges_for(
        self,
        *,
        repository_id: str,
        node_id: str,
        direction: Direction,
        edge_kind: EdgeKind | None = None,
    ) -> list[Edge]:
        source, target = self._columns(direction)
        owner = aliased(GraphNode)
        query = (
            select(GraphEdge)
            .join(owner, owner.id == source)
            .join(GraphNode, GraphNode.id == target)
            .where(
                GraphEdge.repository_id == repository_id,
                owner.repository_id == repository_id,
                GraphNode.repository_id == repository_id,
                source == node_id,
            )
            .order_by(GraphNode.file_path, GraphNode.id, GraphEdge.edge_type)
            .limit(self._max_nodes)
        )
        if edge_kind is not None:
            query = query.where(GraphEdge.edge_type == edge_kind.value)
        return [
            Edge(
                row.source_id,
                row.target_id,
                EdgeKind(row.edge_type),
                row.confidence,
                row.resolution,
            )
            for row in self._session.scalars(query)
        ]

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
        depth = self._max_depth if max_depth is None else min(max_depth, self._max_depth)
        limit = self._max_nodes if max_nodes is None else min(max_nodes, self._max_nodes)
        if depth < 0 or limit < 1:
            raise ValueError("max_depth must be nonnegative and max_nodes positive")
        source, target = self._columns(direction)
        if not self._session.scalar(
            select(GraphNode.id).where(
                GraphNode.id == start_id, GraphNode.repository_id == repository_id
            )
        ):
            return []

        # One bounded, indexed expansion per level. Unlike a path-enumerating
        # recursive CTE, cycles and converging paths cannot fill the result cap.
        found: list[Node] = []
        seen = {start_id}
        frontier = [start_id]
        for _ in range(depth):
            query = (
                select(GraphNode)
                .join(GraphEdge, target == GraphNode.id)
                .where(
                    GraphEdge.repository_id == repository_id,
                    GraphNode.repository_id == repository_id,
                    source.in_(frontier),
                    GraphNode.id.not_in(seen),
                )
                .distinct()
                .order_by(GraphNode.file_path, GraphNode.id)
                .limit(limit - len(found))
            )
            if edge_kind is not None:
                query = query.where(GraphEdge.edge_type == edge_kind.value)
            rows = list(self._session.scalars(query))
            if not rows:
                break
            found.extend(_node(row) for row in rows)
            if len(found) == limit:
                break
            frontier = [row.id for row in rows]
            seen.update(frontier)
        return found
