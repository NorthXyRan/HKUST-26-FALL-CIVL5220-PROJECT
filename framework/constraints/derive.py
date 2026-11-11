"""Derive the requirement graph (typed constraints) implied by a gold program.

Each statement of the gold program becomes the constraints it is meant to realise, phrased
by entity *names* so they can be checked against any other program's snapshot.
"""

from __future__ import annotations

from ..dsl.ast import Program, Ref
from ..sim.simulator import simulate
from ..sim.snapshot import Snapshot
from .core import Constraint, World


def _signed(offset: float, offset_direction: str) -> float:
    return -offset if offset_direction in ("south", "west") else offset


def derive(program: Program, snap: Snapshot | None = None) -> list[Constraint]:
    snap = snap or simulate(program)
    w = World(snap)
    name = lambda ref: w.name_of(ref.name) if isinstance(ref, Ref) else None  # noqa: E731
    out: list[Constraint] = []

    def add(type_: str, sid: str, **args) -> None:
        out.append(Constraint(type_, args, cid=f"c{len(out) + 1}", source=f"gold:{sid}"))

    for s in program.stmts:
        if s.sid in snap.failed or s.sig is None:
            continue
        a, sid = s.args, s.sid
        me = w.name_of(s.var) if s.var else None
        host = name(a.get("module")) or name(a.get("unit"))
        if s.sig == "Module.absolute":
            add("module_size", sid, module=me, length=a["length"], width=a["width"])
        elif s.sig == "Module.relative":
            add("module_size", sid, module=me, length=a["length"], width=a["width"])
            add("module_beside", sid, module=me, anchor=name(a["module"]), direction=a["direction"],
                alignment=a["alignment"], offset=_signed(a["offset"], a["offset_direction"]))
        elif s.sig == "Utils.SplitModule":
            add("module_split", sid, module=name(a["module"]), direction=a["direction"], ratio=a["ratio"])
        elif s.sig == "Utils.MergeModules":
            add("modules_merged", sid, modules=[name(r) for r in a["modules"].items])
        elif s.sig == "Unit.modules":
            add("unit_modules", sid, unit=me, modules=[name(r) for r in a["modules"].items])
        elif s.sig == "Unit.direction":
            mods = [name(r) for r in a["modules"].items]
            add("unit_modules", sid, unit=me, modules=mods)
            for m, depth in zip(mods, a["dimensions"].items):
                add("unit_strip", sid, unit=me, module=m, direction=a["direction"], depth=depth)
        elif s.sig in ("Room.module", "Room.unit"):
            add("room_whole" if a["regular"] else "room_remainder", sid, room=me, host=host)
        elif s.sig in ("Room.unit_direction", "Room.module_direction"):
            add("room_strip", sid, room=me, host=host, direction=a["direction"], depth=a["dimension"])
        elif s.sig in ("Room.unit_corner", "Room.module_corner"):
            add("room_corner", sid, room=me, host=host, corner=a["corner"], length=a["length"],
                width=a["width"], offset_direction=a["offset_direction"], offset=a["offset"])
        elif s.sig == "Room.relative":
            add("room_beside", sid, room=me, anchor=name(a["room"]), direction=a["direction"],
                length=a["length"], width=a["width"], alignment=a["alignment"],
                offset=_signed(a["offset"], a["offset_direction"]))
        elif s.sig == "Room.central":
            add("room_center", sid, room=me, x=a["central_point"].x, y=a["central_point"].y,
                length=a["length"], width=a["width"])
        elif s.sig in ("Utils.CreateDoorForModule", "Utils.CreateDoorForRoom"):
            add("door", sid, host=name(a.get("module") or a.get("room")), side=a["direction"],
                alignment=a["alignment"], offset=a["offset"])
        elif s.sig in ("Utils.CreateDoorOnMidpointForModule", "Utils.CreateDoorOnMidpointForRoom"):
            add("door", sid, host=name(a.get("module") or a.get("room")), side=a["direction"])
        elif s.sig == "Utils.CreateHole":
            add("hole", sid, module=name(a["module"]), side=a["direction"], alignment=a["alignment"],
                offset=a["offset"], width=a["dimension"])
    return out
