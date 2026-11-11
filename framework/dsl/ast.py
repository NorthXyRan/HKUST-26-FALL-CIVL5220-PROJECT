"""Program representation: a flat list of statements over the Text2MBL action language."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Union


@dataclass(frozen=True)
class Ref:
    """Reference to a variable defined by an earlier statement."""
    name: str


@dataclass(frozen=True)
class ListLit:
    elem_type: str                 # "Module" | "double"
    items: tuple[Any, ...]         # Ref (for modules) or numbers


@dataclass(frozen=True)
class UVLit:
    """A 2D point in mm. ``initial_point`` is UVLit(0, 0, name="initial_point")."""
    x: float
    y: float
    name: str | None = None


Value = Union[str, float, int, bool, Ref, ListLit, UVLit, None]


@dataclass
class Stmt:
    sid: str                           # stable statement id, "s1", "s2", ...
    sig: str | None                    # overload id from signatures.BY_ID; None for an index statement
    args: dict[str, Value]             # all parameters, defaults filled in
    explicit: tuple[str, ...] = ()     # parameter names written explicitly in the source
    var: str | None = None             # variable defined by this statement
    decl_type: str | None = None       # declared C# type of `var`
    index_of: tuple[str, int] | None = None   # for `Module m = new_modules[0];`
    line: int = 0                      # 1-based source line
    source: str = ""                   # original text
    satisfies: list[str] = field(default_factory=list)   # constraint ids this statement realises

    def refs(self) -> list[str]:
        """Names of variables this statement reads."""
        out: list[str] = []
        if self.index_of:
            out.append(self.index_of[0])
        for value in self.args.values():
            if isinstance(value, Ref):
                out.append(value.name)
            elif isinstance(value, ListLit):
                out.extend(item.name for item in value.items if isinstance(item, Ref))
        return out


@dataclass
class Program:
    stmts: list[Stmt]

    def by_sid(self, sid: str) -> Stmt:
        for stmt in self.stmts:
            if stmt.sid == sid:
                return stmt
        raise KeyError(sid)

    def definer(self, var: str) -> Stmt | None:
        """Last statement (in order) that defines `var`."""
        found = None
        for stmt in self.stmts:
            if stmt.var == var:
                found = stmt
        return found
