"""Build syntax relationships without resolving runtime import destinations."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass

from app.graph.base import Edge, EdgeKind, Node, NodeKind
from app.parsing.parser import ParseResult

_KINDS = {
    kind.value.lower(): kind for kind in NodeKind if kind not in (NodeKind.FILE, NodeKind.MODULE)
}


@dataclass(frozen=True, slots=True)
class FileGraph:
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]


def extract_relationships(parsed: ParseResult, *, repository_id: str) -> FileGraph:
    """Return one file's graph, suitable for combining into a repository snapshot.

    A file DEFINES each symbol. CONTAINS captures its direct lexical nesting.
    IMPORTS points to a file-scoped module spelling, not a resolved file or a
    guarantee the import succeeds. Its confidence is for the observed syntax.
    """
    path = parsed.file_path

    def node_id(key: str = "") -> str:
        return Node.stable_id(repository_id=repository_id, file_path=path, symbol=key)

    file_node = Node(node_id(), NodeKind.FILE, path, path, language=parsed.language)
    nodes = [file_node]
    edges: list[Edge] = []
    entries = [s for s in parsed.symbols if s.kind in _KINDS]
    multiplicity = Counter(s.qualified_name for s in entries)
    by_name = defaultdict(list)
    definitions = []
    ids = set()
    for symbol in entries:
        identity: tuple[str | int, ...] = (symbol.qualified_name,)
        if multiplicity[symbol.qualified_name] > 1:
            # Separate redefinitions without making ordinary IDs depend on line numbers.
            identity += (symbol.kind, symbol.start_line, symbol.end_line)
        identifier = node_id("symbol:" + json.dumps(identity))
        if identifier in ids:
            continue
        ids.add(identifier)
        node = Node(
            identifier,
            _KINDS[symbol.kind],
            symbol.qualified_name,
            path,
            symbol.start_line,
            symbol.end_line,
            parsed.language,
        )
        nodes.append(node)
        definitions.append((symbol, node))
        by_name[symbol.qualified_name].append(node)

    for symbol, node in definitions:
        edges.append(Edge(file_node.id, node.id, EdgeKind.DEFINES, 1.0, "syntax"))
        parent = file_node
        if symbol.parent is not None:
            candidates = [
                other
                for other in by_name[symbol.parent]
                if other.id != node.id
                and other.start_line is not None
                and other.end_line is not None
                and other.start_line <= symbol.start_line
                and other.end_line >= symbol.end_line
            ]
            # Line-only metadata cannot disambiguate same-span parents.
            if len(candidates) != 1:
                continue
            parent = candidates[0]
        edges.append(Edge(parent.id, node.id, EdgeKind.CONTAINS, 1.0, "syntax"))

    for module in dict.fromkeys(ref.module for ref in parsed.imports if ref.module):
        target = Node(
            node_id("import:" + module), NodeKind.MODULE, module, path, language=parsed.language
        )
        nodes.append(target)
        edges.append(Edge(file_node.id, target.id, EdgeKind.IMPORTS, 1.0, "unresolved"))
    return FileGraph(tuple(nodes), tuple(edges))
