"""Statement dependency graph.

An edge ``a -> b`` means statement ``b`` reads a variable defined by ``a`` (or mutates an
object ``a`` created, e.g. a door on a room).  Repair scopes are closures over this graph:
patching ``a`` re-executes every descendant, and descendants are the objects whose
geometry may change.
"""

from __future__ import annotations

from collections import defaultdict

from .ast import Program


class DependencyGraph:
    def __init__(self, program: Program):
        self.program = program
        self.order = [s.sid for s in program.stmts]
        self.parents: dict[str, set[str]] = defaultdict(set)
        self.children: dict[str, set[str]] = defaultdict(set)
        defined: dict[str, str] = {}
        for stmt in program.stmts:
            for name in stmt.refs():
                if name in defined:
                    self._edge(defined[name], stmt.sid)
            if stmt.var:
                defined[stmt.var] = stmt.sid
        # Rooms with regular=false fill "whatever is left" of their host, so they depend on the
        # other rooms that share the host, regardless of declaration order.
        hosts: dict[str, list[str]] = defaultdict(list)
        remainders: list[tuple[str, str]] = []
        for stmt in program.stmts:
            if stmt.sig in ("Room.module", "Room.unit"):
                host = stmt.args.get("module") or stmt.args.get("unit")
                if stmt.args.get("regular") is False:
                    remainders.append((stmt.sid, host.name))
                    continue
            if stmt.sig and stmt.sig.startswith("Room."):
                for key in ("module", "unit"):
                    if stmt.args.get(key) is not None:
                        hosts[stmt.args[key].name].append(stmt.sid)
        for sid, host in remainders:
            for other in hosts.get(host, []):
                if other != sid:
                    self._edge(other, sid)

    def _edge(self, a: str, b: str) -> None:
        self.children[a].add(b)
        self.parents[b].add(a)

    def _closure(self, start: set[str], step: dict[str, set[str]]) -> set[str]:
        seen, stack = set(), list(start)
        while stack:
            node = stack.pop()
            for nxt in step.get(node, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return seen

    def descendants(self, sids: set[str] | str) -> set[str]:
        return self._closure({sids} if isinstance(sids, str) else set(sids), self.children)

    def ancestors(self, sids: set[str] | str) -> set[str]:
        return self._closure({sids} if isinstance(sids, str) else set(sids), self.parents)

    def sorted(self, sids: set[str]) -> list[str]:
        return [s for s in self.order if s in sids]

    def to_dict(self) -> dict[str, list[str]]:
        return {sid: self.sorted(self.children.get(sid, set())) for sid in self.order}
