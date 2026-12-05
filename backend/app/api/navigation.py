"""Read-only Python call evidence at the repository's indexed Git revision.

A call site is observed syntax; a destination is always inferred, not a runtime
guarantee. Dynamic, external and ambiguous targets are left unresolved.
"""

from __future__ import annotations

import ast
import re
import subprocess
from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import PurePosixPath

MAX_FILES = 250
MAX_FILE_BYTES = 96_000
MAX_BYTES = 5_000_000
MAX_ROWS = 60
_REVISION = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
Function = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass(frozen=True)
class Symbol:
    id: str
    name: str
    file: str
    start_line: int
    end_line: int
    is_test: bool


@dataclass(frozen=True)
class Call:
    caller: Symbol
    target: Symbol | None
    expression: str
    line: int
    reason: str

    def output(self, depth: int = 1) -> dict:
        return {
            **asdict(self),
            "depth": depth,
            "site": "observed",
            "resolution": "inferred" if self.target else "unresolved",
        }


@dataclass
class Index:
    symbols: list[Symbol]
    calls: list[Call]
    files_scanned: int
    files_omitted: int

    def explore(self, query: str, mode: str, max_depth: int = 3) -> dict:
        exact = [s for s in self.symbols if query in (s.id, s.name, s.name.rsplit(".", 1)[-1])]
        if not exact:
            exact = [s for s in self.symbols if query.casefold() in s.name.casefold()]
        result = {
            "matches": [asdict(s) for s in exact[:20]],
            "symbol": None,
            "links": [],
            "gaps": [],
            "files_scanned": self.files_scanned,
            "files_omitted": self.files_omitted,
            "limited": len(exact) > 20,
        }
        if len(exact) != 1:
            return result
        root = exact[0]
        result["symbol"] = asdict(root)
        incoming = mode == "impact"
        by_id = defaultdict(list)
        for call in self.calls:
            if not incoming or call.target:
                by_id[call.target.id if incoming else call.caller.id].append(call)
        todo = deque([(root.id, 0)])
        visited = {root.id}
        while todo:
            identifier, depth = todo.popleft()
            if depth >= max_depth:
                if by_id[identifier]:
                    result["limited"] = True
                continue
            for call in by_id[identifier]:
                bucket = result["links"] if call.target else result["gaps"]
                if len(bucket) >= MAX_ROWS:
                    result["limited"] = True
                    continue
                bucket.append(call.output(depth + 1))
                if not call.target:
                    continue
                neighbor = call.caller.id if incoming else call.target.id
                if neighbor not in visited:
                    visited.add(neighbor)
                    todo.append((neighbor, depth + 1))
        if incoming:
            # Name-matching unresolved sites are hints only, never listed as callers.
            name = root.name.rsplit(".", 1)[-1]
            possible = [
                c for c in self.calls if not c.target and c.expression.rsplit(".", 1)[-1] == name
            ]
            result["gaps"] = [call.output() for call in possible[:MAX_ROWS]]
            result["limited"] = result["limited"] or len(possible) > MAX_ROWS
        return result


def _module(path: str) -> str:
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if len(parts) > 2 and parts[0] in {"backend", "src"}:
        parts.pop(0)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _walk_body(body: list[ast.stmt]):
    work = list(reversed(body))
    while work:
        node = work.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            work.extend(reversed(list(ast.iter_child_nodes(node))))


def _dotted(node: ast.expr) -> str:
    names = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return "<dynamic call>"
    return ".".join([node.id, *reversed(names)])


def build_index(sources: dict[str, bytes], omitted: int = 0) -> Index:
    skipped = 0
    symbols: list[Symbol] = []
    methods: list[tuple[Symbol, Function, str, dict[str, str]]] = []
    definitions = defaultdict(list)
    eligible = (ast.FunctionDef, ast.AsyncFunctionDef)
    for path, text in sorted(sources.items()):
        try:
            tree = ast.parse(text)
        except (ValueError, SyntaxError, RecursionError):
            skipped += 1
            continue
        mod = _module(path)
        package = mod.split(".") if path.endswith("/__init__.py") else mod.split(".")[:-1]
        imports = {}
        for item in tree.body:
            if isinstance(item, ast.Import):
                imports.update(
                    {
                        n.asname or n.name.split(".")[0]: n.name
                        if n.asname
                        else n.name.split(".")[0]
                        for n in item.names
                    }
                )
            elif isinstance(item, ast.ImportFrom):
                up = item.level - 1
                if item.level and (not package or up >= len(package)):
                    continue
                prefix = ".".join(
                    [
                        *(package[: len(package) - up] if item.level else []),
                        *([item.module] if item.module else []),
                    ]
                )
                imports.update(
                    {n.asname or n.name: f"{prefix}.{n.name}" for n in item.names if n.name != "*"}
                )
        test_path = (
            PurePosixPath(path).name.startswith("test_") or "tests" in PurePosixPath(path).parts
        )
        for item in tree.body:
            if isinstance(item, ast.ClassDef):
                bodies = [
                    (f"{item.name}.{f.name}", f) for f in item.body if isinstance(f, eligible)
                ]
            elif isinstance(item, eligible):
                bodies = [(item.name, item)]
            else:
                continue
            for local, function in bodies:
                name = ".".join(part for part in (mod, local) if part)
                symbol = Symbol(
                    f"{path}:{function.lineno}",
                    name,
                    path,
                    function.lineno,
                    function.end_lineno or function.lineno,
                    test_path and function.name.startswith("test_"),
                )
                symbols.append(symbol)
                definitions[name].append(symbol)
                methods.append((symbol, function, mod, imports))

    calls = []
    for symbol, function, mod, imports in methods:
        body = list(_walk_body(function.body))
        args = function.args
        bound = {
            arg.arg
            for arg in [
                *args.posonlyargs,
                *args.args,
                *args.kwonlyargs,
                *([args.vararg] if args.vararg else []),
                *([args.kwarg] if args.kwarg else []),
            ]
        }
        bound.update(
            n.id
            for n in body
            if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del))
        )
        bound.update(n.name for n in body if isinstance(n, (*eligible, ast.ClassDef)))
        bound.update(
            n.asname or n.name.split(".")[0]
            for node in body
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for n in node.names
        )
        for node in body:
            if not isinstance(node, ast.Call):
                continue
            expr = _dotted(node.func)
            head, _, rest = expr.partition(".")
            key = f"{mod}.{expr}" if mod else expr
            if head in {"self", "cls"} and rest and symbol.name.count(".") > mod.count(".") + 1:
                key = f"{symbol.name.rsplit('.', 1)[0]}.{rest}"
            elif head in bound:
                key = ""
            elif head in imports:
                key = imports[head] + (f".{rest}" if rest else "")
            matches = definitions.get(key, ())
            target = matches[0] if len(matches) == 1 else None
            reason = (
                "Unique static name match"
                if target
                else ("Ambiguous static name" if matches else "Dynamic, external or not indexed")
            )
            calls.append(Call(symbol, target, expr, node.lineno, reason))
    return Index(symbols, calls, len(sources) - skipped, omitted + skipped)


def _git(root: str, *args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(
        ["git", "--no-replace-objects", "-C", root, *args],
        input=data,
        capture_output=True,
        timeout=20,
        check=True,
    ).stdout


@lru_cache(maxsize=4)
def indexed_revision(root: str, revision: str) -> Index:
    if not _REVISION.fullmatch(revision):
        raise ValueError("Invalid indexed revision")
    entries = _git(root, "ls-tree", "-rzl", revision, "--").split(b"\0")
    selected = []
    total = omitted = 0
    for entry in filter(None, entries):
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid, size = meta.split()
        if not name.endswith(b".py") or mode not in (b"100644", b"100755") or kind != b"blob":
            continue
        length = int(size)
        if length > MAX_FILE_BYTES or total + length > MAX_BYTES or len(selected) >= MAX_FILES:
            omitted += 1
            continue
        selected.append((name.decode("utf-8", errors="replace"), oid, length))
        total += length
    if not selected:
        return Index([], [], 0, omitted)
    raw = _git(root, "cat-file", "--batch", data=b"".join(oid + b"\n" for _, oid, _ in selected))
    start = 0
    sources = {}
    for name, oid, length in selected:
        end = raw.index(b"\n", start)
        if raw[start:end] != oid + b" blob " + str(length).encode():
            raise ValueError("Indexed snapshot could not be read")
        first = end + 1
        sources[name] = raw[first : first + length]
        start = first + length + 1
    index = build_index(sources)
    index.files_omitted += omitted
    return index
