"""Snapshot: the geometry produced by executing a program (simulator or Revit).

Both execution back-ends must emit this structure, so the verifier never needs to know
which one ran.  All lengths are millimetres; x points east, y points north; rectangles
are (x, y) = south-west corner, length along x, width along y.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

Side = Literal["north", "south", "east", "west"]


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    length: float
    width: float

    @property
    def x2(self) -> float:
        return self.x + self.length

    @property
    def y2(self) -> float:
        return self.y + self.width

    @property
    def area(self) -> float:
        return self.length * self.width

    def side(self, side: Side) -> tuple[float, float, float]:
        """(fixed coordinate, start, end) of one side: y for north/south, x for east/west."""
        if side == "north":
            return self.y2, self.x, self.x2
        if side == "south":
            return self.y, self.x, self.x2
        if side == "east":
            return self.x2, self.y, self.y2
        return self.x, self.y, self.y2

    def contains_point(self, px: float, py: float, tol: float = 1e-6) -> bool:
        return self.x - tol <= px <= self.x2 + tol and self.y - tol <= py <= self.y2 + tol

    def contains(self, other: "Rect", tol: float = 1e-6) -> bool:
        return (other.x >= self.x - tol and other.y >= self.y - tol
                and other.x2 <= self.x2 + tol and other.y2 <= self.y2 + tol)

    def overlap_area(self, other: "Rect") -> float:
        dx = min(self.x2, other.x2) - max(self.x, other.x)
        dy = min(self.y2, other.y2) - max(self.y, other.y)
        return dx * dy if dx > 0 and dy > 0 else 0.0

    @staticmethod
    def bbox(rects: list["Rect"]) -> "Rect":
        x, y = min(r.x for r in rects), min(r.y for r in rects)
        return Rect(x, y, max(r.x2 for r in rects) - x, max(r.y2 for r in rects) - y)


@dataclass
class ModuleGeom:
    var: str
    name: str
    rect: Rect
    sid: str
    split_from: str | None = None      # parent module var if produced by SplitModule
    superseded: bool = False           # True once this module has been split
    merge_group: int | None = None     # index into Snapshot.merges


@dataclass
class UnitGeom:
    var: str
    name: str
    rect: Rect                         # bounding box
    parts: list[Rect]                  # actual region (union of parts)
    modules: list[str]
    sid: str


@dataclass
class RoomGeom:
    var: str
    name: str
    rect: Rect                         # bounding box (equal to region for kind == "rect")
    kind: Literal["rect", "whole", "remainder"]  # whole = the entire host; remainder = host minus its other rooms
    unit: str
    module: str | None
    open: bool                         # True: boundary lines instead of walls
    sid: str


@dataclass
class OpeningGeom:
    kind: Literal["door", "hole"]
    host: str                          # module or room var
    host_type: Literal["Module", "Room"]
    side: Side
    fixed: float                       # y of a north/south wall, x of an east/west wall
    start: float                       # along-wall interval [start, end]
    end: float
    sid: str
    set: str = "none"                  # door recess (C#: any value other than "none" recesses)
    set_dimension: float = 0.0

    @property
    def center(self) -> tuple[float, float]:
        mid = (self.start + self.end) / 2
        return (mid, self.fixed) if self.side in ("north", "south") else (self.fixed, mid)

    @property
    def width(self) -> float:
        return self.end - self.start


@dataclass
class Diagnostic:
    sid: str
    level: Literal["error", "warning"]
    code: str
    message: str


@dataclass
class Snapshot:
    modules: list[ModuleGeom] = field(default_factory=list)
    units: list[UnitGeom] = field(default_factory=list)
    rooms: list[RoomGeom] = field(default_factory=list)
    openings: list[OpeningGeom] = field(default_factory=list)
    merges: list[list[str]] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    executed: list[str] = field(default_factory=list)   # sids that ran successfully
    failed: list[str] = field(default_factory=list)     # sids that raised or were skipped
    backend: str = "sim"

    @property
    def ok(self) -> bool:
        return not self.failed

    def module(self, var: str) -> ModuleGeom | None:
        return next((m for m in self.modules if m.var == var), None)

    def room(self, var: str) -> RoomGeom | None:
        return next((r for r in self.rooms if r.var == var), None)

    def unit(self, var: str) -> UnitGeom | None:
        return next((u for u in self.units if u.var == var), None)

    def live_modules(self) -> list[ModuleGeom]:
        return [m for m in self.modules if not m.superseded]

    def objects_of(self, sid: str) -> list[str]:
        """Vars (or opening labels) created by a statement."""
        out = [o.var for o in (*self.modules, *self.units, *self.rooms) if o.sid == sid]
        out += [f"{o.kind}@{o.host}.{o.side}" for o in self.openings if o.sid == sid]
        return out

    def to_dict(self) -> dict:
        return asdict(self)
