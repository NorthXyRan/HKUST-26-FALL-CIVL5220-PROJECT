"""Constraint machinery: registry, world view over a snapshot, verification report.

A constraint type is a plain function decorated with ``@constraint``.  Its keyword
parameters are the constraint's arguments (names refer to entities by their *names*, e.g.
"Module 2", "Bathroom"); its docstring is shown to the Planner; it returns a ``Check``.
Well-formedness rules are registered the same way with ``wellformed=True`` and take no
arguments; they yield one ``Check`` per violation.

Everything the agents and the gate need flows through ``verify(snapshot, constraints)``.
"""

from __future__ import annotations

import inspect
import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from ..sim.snapshot import ModuleGeom, Rect, RoomGeom, Snapshot, UnitGeom

TOL = 1.0          # mm, geometric equality
DOOR_TOL = 50.0    # mm, door position tolerance


# --------------------------------------------------------------------------- data
@dataclass(frozen=True)
class Constraint:
    type: str
    args: dict[str, Any]
    cid: str = ""
    hard: bool = True
    source: str = ""          # brief span, or "gold:s3" when derived from a gold program

    def describe(self) -> str:
        inner = ", ".join(f"{k}={v!r}" for k, v in self.args.items())
        return f"{self.type}({inner})"

    def to_dict(self) -> dict:
        return {"cid": self.cid, "type": self.type, "args": self.args, "hard": self.hard, "source": self.source}

    @staticmethod
    def from_dict(d: dict) -> "Constraint":
        return Constraint(d["type"], dict(d.get("args", {})), d.get("cid", ""), d.get("hard", True), d.get("source", ""))


@dataclass
class Check:
    ok: bool
    message: str = ""
    residual: float = 0.0
    subjects: tuple[str, ...] = ()     # extra entity names implicated (beyond the constraint's own)
    sids: tuple[str, ...] = ()         # statements implicated directly (e.g. a failing statement)


@dataclass
class Result:
    cid: str
    type: str
    ok: bool
    hard: bool
    message: str
    residual: float
    subjects: tuple[str, ...]
    sids: tuple[str, ...]
    constraint: Constraint | None = None


@dataclass
class Report:
    results: list[Result] = field(default_factory=list)

    @property
    def failed(self) -> list[Result]:
        return [r for r in self.results if not r.ok]

    @property
    def hard_failed(self) -> list[Result]:
        return [r for r in self.results if not r.ok and r.hard]

    def passed_ids(self, hard_only: bool = True) -> set[str]:
        return {r.cid for r in self.results if r.ok and (r.hard or not hard_only)}

    def failed_ids(self, hard_only: bool = True) -> set[str]:
        return {r.cid for r in self.results if not r.ok and (r.hard or not hard_only)}

    @property
    def solved(self) -> bool:
        return not self.hard_failed

    def feedback(self, limit: int = 20) -> str:
        """Human/LLM-readable list of hard failures."""
        lines = [f"- [{r.cid}] {r.message}" for r in self.hard_failed[:limit]]
        if len(self.hard_failed) > limit:
            lines.append(f"- ... and {len(self.hard_failed) - limit} more")
        return "\n".join(lines) or "(no failures)"


# --------------------------------------------------------------------------- registry
@dataclass(frozen=True)
class ConstraintType:
    name: str
    fn: Callable
    params: tuple[inspect.Parameter, ...]
    entity_params: tuple[str, ...]     # parameters that name entities (used for localisation)
    wellformed: bool
    hard: bool
    doc: str

    def signature(self) -> str:
        parts = []
        for p in self.params:
            parts.append(p.name if p.default is inspect.Parameter.empty else f"{p.name}={p.default!r}")
        return f"{self.name}({', '.join(parts)})"


REGISTRY: dict[str, ConstraintType] = {}


def constraint(entities: Iterable[str] = (), wellformed: bool = False, hard: bool = True):
    def register(fn: Callable) -> Callable:
        params = tuple(p for p in inspect.signature(fn).parameters.values() if p.name != "w")
        REGISTRY[fn.__name__] = ConstraintType(fn.__name__, fn, params, tuple(entities), wellformed, hard,
                                               inspect.cleandoc(fn.__doc__ or ""))
        return fn
    return register


def validate(c: Constraint) -> str | None:
    """None if `c` is a well-typed instance of a registered (non-wellformed) type."""
    ct = REGISTRY.get(c.type)
    if ct is None or ct.wellformed:
        return f"unknown constraint type {c.type!r}"
    names = {p.name for p in ct.params}
    if extra := set(c.args) - names:
        return f"{c.type}: unknown arguments {sorted(extra)}"
    if missing := [p.name for p in ct.params if p.default is inspect.Parameter.empty and p.name not in c.args]:
        return f"{c.type}: missing arguments {missing}"
    return None


# --------------------------------------------------------------------------- world
def norm(name: str) -> str:
    return re.sub(r"[\s_]+", " ", str(name).strip().lower())


class World:
    """Name-based view of a snapshot (agents and briefs talk about names, not variables)."""

    def __init__(self, snap: Snapshot):
        self.snap = snap
        self._modules = {norm(m.name): m for m in snap.modules}
        self._live = {norm(m.name): m for m in snap.live_modules()}
        self._units = {norm(u.name): u for u in snap.units}
        self._rooms = {norm(r.name): r for r in snap.rooms}
        self._by_var = {**{m.var: m for m in snap.modules}, **{u.var: u for u in snap.units},
                        **{r.var: r for r in snap.rooms}}

    def module(self, name: str) -> ModuleGeom | None:
        return self._modules.get(norm(name))

    def unit(self, name: str) -> UnitGeom | None:
        return self._units.get(norm(name))

    def room(self, name: str) -> RoomGeom | None:
        return self._rooms.get(norm(name))

    def host(self, name: str) -> ModuleGeom | UnitGeom | None:
        return self.module(name) or self.unit(name)

    def any(self, name: str):
        return self.module(name) or self.unit(name) or self.room(name)

    def by_var(self, var: str):
        return self._by_var.get(var)

    def name_of(self, var: str) -> str | None:
        obj = self.by_var(var)
        return obj.name if obj else None

    def sids_for(self, name: str) -> set[str]:
        """Statements that created entity `name`, plus openings hosted on it."""
        obj = self.any(name)
        if obj is None:
            return set()
        sids = {obj.sid}
        sids |= {o.sid for o in self.snap.openings if o.host == obj.var}
        return sids


def missing(kind: str, name: str) -> Check:
    return Check(False, f"{kind} {name!r} does not exist", math.inf)


def rect_residual(actual: Rect, expected: Rect) -> float:
    return max(abs(actual.x - expected.x), abs(actual.y - expected.y),
               abs(actual.length - expected.length), abs(actual.width - expected.width))


def fmt_rect(r: Rect) -> str:
    return f"(x={r.x:g}, y={r.y:g}, {r.length:g}x{r.width:g})"


# --------------------------------------------------------------------------- verify
def verify(snap: Snapshot, constraints: Iterable[Constraint], wellformed: bool = True,
           extra: Iterable[Result] = ()) -> Report:
    world = World(snap)
    report = Report(list(extra))
    for c in constraints:
        ct = REGISTRY[c.type]
        try:
            check = ct.fn(world, **c.args)
        except Exception as exc:     # a malformed constraint must not crash verification
            check = Check(False, f"{c.describe()}: could not be checked ({exc})", math.inf)
        subjects = tuple(str(c.args[p]) for p in ct.entity_params if p in c.args) + check.subjects
        sids = set(check.sids)
        for s in subjects:
            sids |= world.sids_for(s)
        message = check.message if check.ok else f"{c.describe()}: {check.message}"
        report.results.append(Result(c.cid, c.type, check.ok, c.hard, message, check.residual,
                                     subjects, tuple(sorted(sids)), c))
    if wellformed:
        for ct in REGISTRY.values():
            if not ct.wellformed:
                continue
            for check in ct.fn(world):
                key = "|".join(check.subjects or check.sids) or "-"
                sids = set(check.sids)
                for s in check.subjects:
                    sids |= world.sids_for(s)
                report.results.append(Result(f"wf:{ct.name}:{key}", ct.name, False, ct.hard, check.message,
                                             check.residual, check.subjects, tuple(sorted(sids))))
    return report
