"""Fast geometric executor for Text2MBL programs (no Revit needed).

Semantics follow the C# library in revit/text2mbl_csharp at the level of module/room
rectangles and wall openings.  Known simplifications (to be calibrated against Revit):
  * walls are zero-thickness lines on rectangle boundaries (C# insets module walls 0.25 ft);
  * whole / remainder rooms (regular=true/false on a whole host) are reported by the host's bounding box;
  * door recesses (set != "none") are recorded but not modelled geometrically.

``quirks="text2mbl"`` reproduces a bug in Text2MBL's coordinate.py so that our output can
be compared line-for-line with the dataset's ``coordinate`` field: for
``new Unit(..., direction, dimensions)`` it takes each module's *full* size instead of the
strip of depth ``dimension`` when computing the unit's bounding box.
"""

from __future__ import annotations

from ..dsl.ast import Program, Stmt
from ..dsl.signatures import DOOR_WIDTH, MODULE_DOOR_EDGE, ROOM_DOOR_EDGE
from .snapshot import Diagnostic, ModuleGeom, OpeningGeom, Rect, RoomGeom, Snapshot, UnitGeom

NS = ("north", "south")


class SimError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def format_name(var: str) -> str:
    """Text2MBL's naming for split halves: module_4_north -> 'Module 4 North'."""
    return " ".join(part.capitalize() for part in var.split("_"))


def _strip(rect: Rect, side: str, depth: float) -> Rect:
    if side == "north":
        return Rect(rect.x, rect.y2 - depth, rect.length, depth)
    if side == "south":
        return Rect(rect.x, rect.y, rect.length, depth)
    if side == "west":
        return Rect(rect.x, rect.y, depth, rect.width)
    if side == "east":
        return Rect(rect.x2 - depth, rect.y, depth, rect.width)
    raise SimError("bad_direction", f"invalid direction {side!r}")


def _place_next_to(anchor: Rect, direction: str, length: float, width: float,
                   alignment: str, offset_direction: str, offset: float) -> tuple[Rect, list[str]]:
    """Shared by Module.relative and Room.relative (identical rules in the C#/Python)."""
    warnings = []
    if offset_direction in ("south", "west"):
        offset = -offset
    if direction in NS:
        if alignment not in ("west", "east", "none"):
            warnings.append(f"alignment {alignment!r} is not west/east/none for a {direction} placement; treated as east")
        if offset and offset_direction in NS:
            warnings.append(f"offset_direction {offset_direction!r} is parallel to the placement direction")
        x = anchor.x + offset if alignment in ("west", "none") else anchor.x2 - length + offset
        y = anchor.y2 if direction == "north" else anchor.y - width
    elif direction in ("east", "west"):
        if alignment not in ("north", "south", "none"):
            warnings.append(f"alignment {alignment!r} is not north/south/none for a {direction} placement; treated as north")
        if offset and offset_direction in ("east", "west"):
            warnings.append(f"offset_direction {offset_direction!r} is parallel to the placement direction")
        y = anchor.y + offset if alignment in ("south", "none") else anchor.y2 - width + offset
        x = anchor.x - length if direction == "west" else anchor.x2
    else:
        raise SimError("bad_direction", f"invalid direction {direction!r}")
    return Rect(x, y, length, width), warnings


def _corner_rect(host: Rect, corner: str, length: float, width: float,
                 offset_direction: str, offset: float) -> tuple[Rect, list[str]]:
    rules = {  # corner -> (x, y, offset directions that apply)
        "southeast": (host.x2 - length, host.y, {"west": (-1, 0), "north": (0, 1)}),
        "southwest": (host.x, host.y, {"east": (1, 0), "north": (0, 1)}),
        "northwest": (host.x, host.y2 - width, {"east": (1, 0), "south": (0, -1)}),
        "northeast": (host.x2 - length, host.y2 - width, {"west": (-1, 0), "south": (0, -1)}),
    }
    if corner not in rules:
        raise SimError("bad_corner", f"invalid corner {corner!r}")
    x, y, allowed = rules[corner]
    warnings = []
    if offset_direction in allowed:
        dx, dy = allowed[offset_direction]
        x, y = x + dx * offset, y + dy * offset
    elif offset_direction != "none" and offset:
        warnings.append(f"offset_direction {offset_direction!r} points out of the {corner} corner; offset ignored")
    return Rect(x, y, length, width), warnings


def _positive(*pairs: tuple[str, float]) -> None:
    for name, value in pairs:
        if value <= 0:
            raise SimError("nonpositive_size", f"{name} must be > 0, got {value}")


class Simulator:
    def __init__(self, quirks: str | None = None):
        self.quirks = quirks

    def run(self, program: Program) -> Snapshot:
        snap = Snapshot(backend="sim" if not self.quirks else f"sim[{self.quirks}]")
        env: dict[str, object] = {}
        failed_vars: set[str] = set()
        for stmt in program.stmts:
            missing = [name for name in stmt.refs() if name not in env]
            if missing:
                bad = [m for m in missing if m in failed_vars]
                code = "skipped_dependency" if bad else "undefined_variable"
                snap.diagnostics.append(Diagnostic(stmt.sid, "error", code,
                                                   f"depends on {missing} which {'failed' if bad else 'is undefined'}"))
                snap.failed.append(stmt.sid)
                if stmt.var:
                    failed_vars.add(stmt.var)
                continue
            try:
                warnings = self._exec(stmt, env, snap) or []
                for message in warnings:
                    snap.diagnostics.append(Diagnostic(stmt.sid, "warning", "suspicious_argument", message))
                snap.executed.append(stmt.sid)
            except SimError as exc:
                snap.diagnostics.append(Diagnostic(stmt.sid, "error", exc.code, str(exc)))
                snap.failed.append(stmt.sid)
                if stmt.var:
                    failed_vars.add(stmt.var)
        return snap

    # ------------------------------------------------------------------ dispatch
    def _exec(self, stmt: Stmt, env: dict, snap: Snapshot) -> list[str] | None:
        if stmt.index_of:
            source, index = stmt.index_of
            halves = env[source]
            if not isinstance(halves, list) or not 0 <= index < len(halves):
                raise SimError("index_error", f"{source}[{index}] is out of range")
            module = halves[index]
            module.var = stmt.var          # the half is now known by the user's variable name
            env[stmt.var] = module
            return None
        a = stmt.args
        g = lambda name: env[a[name].name]      # noqa: E731  resolve a Ref argument
        handler = getattr(self, "_" + stmt.sig.replace(".", "_"))
        return handler(stmt, a, g, env, snap)

    # ------------------------------------------------------------------ modules
    def _Module_absolute(self, stmt, a, g, env, snap):
        _positive(("length", a["length"]), ("width", a["width"]))
        m = ModuleGeom(stmt.var, a["name"], Rect(a["point"].x, a["point"].y, a["length"], a["width"]), stmt.sid)
        snap.modules.append(m)
        env[stmt.var] = m

    def _Module_relative(self, stmt, a, g, env, snap):
        _positive(("length", a["length"]), ("width", a["width"]))
        rect, warnings = _place_next_to(g("module").rect, a["direction"], a["length"], a["width"],
                                        a["alignment"], a["offset_direction"], a["offset"])
        m = ModuleGeom(stmt.var, a["name"], rect, stmt.sid)
        snap.modules.append(m)
        env[stmt.var] = m
        return warnings

    def _Utils_SplitModule(self, stmt, a, g, env, snap):
        parent: ModuleGeom = g("module")
        ratio, r = a["ratio"], parent.rect
        if not 0 < ratio < 1:
            raise SimError("bad_ratio", f"ratio must be in (0, 1), got {ratio}")
        if a["direction"] == "north-south":
            first = Rect(r.x, r.y, r.length * ratio, r.width)
            halves = [("west", first), ("east", Rect(first.x2, r.y, r.length * (1 - ratio), r.width))]
        else:
            north = Rect(r.x, r.y2 - r.width * ratio, r.length, r.width * ratio)
            halves = [("north", north), ("south", Rect(r.x, r.y, r.length, r.width * (1 - ratio)))]
        parent.superseded = True
        out = []
        for side, rect in halves:
            var = f"{parent.var}_{side}"
            m = ModuleGeom(var, format_name(var), rect, stmt.sid, split_from=parent.var)
            snap.modules.append(m)
            out.append(m)
        if stmt.var:
            env[stmt.var] = out

    def _Utils_MergeModules(self, stmt, a, g, env, snap):
        mods = [env[ref.name] for ref in a["modules"].items]
        if len(mods) < 2:
            raise SimError("bad_merge", "MergeModules needs at least two modules")
        group = len(snap.merges)
        snap.merges.append([m.var for m in mods])
        for m in mods:
            m.merge_group = group

    # ------------------------------------------------------------------ units
    def _Unit_modules(self, stmt, a, g, env, snap):
        mods = [env[ref.name] for ref in a["modules"].items]
        if not mods:
            raise SimError("empty_unit", "unit has no modules")
        parts = [m.rect for m in mods]
        u = UnitGeom(stmt.var, a["name"], Rect.bbox(parts), parts, [m.var for m in mods], stmt.sid)
        snap.units.append(u)
        env[stmt.var] = u

    def _Unit_direction(self, stmt, a, g, env, snap):
        mods = [env[ref.name] for ref in a["modules"].items]
        dims = list(a["dimensions"].items)
        if not mods or len(mods) != len(dims):
            raise SimError("bad_unit", f"{len(mods)} modules but {len(dims)} dimensions")
        parts = []
        for m, d in zip(mods, dims):
            _positive(("dimension", d))
            parts.append(_strip(m.rect, a["direction"], d))
        bbox = Rect.bbox(parts)
        if self.quirks == "text2mbl":
            bbox = Rect.bbox([Rect(p.x, p.y, m.rect.length, m.rect.width) for p, m in zip(parts, mods)])
        u = UnitGeom(stmt.var, a["name"], bbox, parts, [m.var for m in mods], stmt.sid)
        snap.units.append(u)
        env[stmt.var] = u

    # ------------------------------------------------------------------ rooms
    def _add_room(self, stmt, a, rect, kind, env, snap, module=None, open_=False):
        room = RoomGeom(stmt.var, a["name"], rect, kind, a["unit"].name, module, open_, stmt.sid)
        snap.rooms.append(room)
        env[stmt.var] = room

    def _Room_module(self, stmt, a, g, env, snap):
        self._add_room(stmt, a, g("module").rect, "whole" if a["regular"] else "remainder", env, snap,
                       module=g("module").var)

    def _Room_unit(self, stmt, a, g, env, snap):
        self._add_room(stmt, a, g("unit").rect, "whole" if a["regular"] else "remainder", env, snap)

    def _Room_central(self, stmt, a, g, env, snap):
        _positive(("length", a["length"]), ("width", a["width"]))
        c = a["central_point"]
        rect = Rect(c.x - a["length"] / 2, c.y - a["width"] / 2, a["length"], a["width"])
        self._add_room(stmt, a, rect, "rect", env, snap)

    def _Room_unit_direction(self, stmt, a, g, env, snap):
        _positive(("dimension", a["dimension"]))
        self._add_room(stmt, a, _strip(g("unit").rect, a["direction"], a["dimension"]), "rect", env, snap,
                       open_=a["open"])

    def _Room_module_direction(self, stmt, a, g, env, snap):
        _positive(("dimension", a["dimension"]))
        self._add_room(stmt, a, _strip(g("module").rect, a["direction"], a["dimension"]), "rect", env, snap,
                       module=g("module").var, open_=a["open"])

    def _Room_unit_corner(self, stmt, a, g, env, snap):
        _positive(("length", a["length"]), ("width", a["width"]))
        rect, warnings = _corner_rect(g("unit").rect, a["corner"], a["length"], a["width"],
                                      a["offset_direction"], a["offset"])
        self._add_room(stmt, a, rect, "rect", env, snap, open_=a["open"])
        return warnings

    def _Room_module_corner(self, stmt, a, g, env, snap):
        _positive(("length", a["length"]), ("width", a["width"]))
        rect, warnings = _corner_rect(g("module").rect, a["corner"], a["length"], a["width"],
                                      a["offset_direction"], a["offset"])
        self._add_room(stmt, a, rect, "rect", env, snap, module=g("module").var, open_=a["open"])
        return warnings

    def _Room_relative(self, stmt, a, g, env, snap):
        _positive(("length", a["length"]), ("width", a["width"]))
        rect, warnings = _place_next_to(g("room").rect, a["direction"], a["length"], a["width"],
                                        a["alignment"], a["offset_direction"], a["offset"])
        self._add_room(stmt, a, rect, "rect", env, snap, open_=a["open"])
        return warnings

    # ------------------------------------------------------------------ openings
    def _door(self, stmt, host, host_type, side, alignment, offset, edge, a, snap):
        fixed, start, end = host.rect.side(side)
        warnings = []
        along_start = "west" if side in NS else "south"
        along_end = "east" if side in NS else "north"
        if alignment == along_start:
            center = start + offset + edge
        elif alignment == along_end:
            center = end - offset - edge
        else:
            if alignment not in ("none", None):
                warnings.append(f"alignment {alignment!r} is not valid on a {side} wall; door placed at the midpoint")
            center = (start + end) / 2
        snap.openings.append(OpeningGeom("door", host.var, host_type, side, fixed,
                                         center - DOOR_WIDTH / 2, center + DOOR_WIDTH / 2, stmt.sid,
                                         a.get("set", "none"), a.get("set_dimension", 0)))
        return warnings

    def _Utils_CreateDoorForModule(self, stmt, a, g, env, snap):
        return self._door(stmt, g("module"), "Module", a["direction"], a["alignment"], a["offset"],
                          MODULE_DOOR_EDGE, a, snap)

    def _Utils_CreateDoorOnMidpointForModule(self, stmt, a, g, env, snap):
        return self._door(stmt, g("module"), "Module", a["direction"], None, 0, 0, a, snap)

    def _Utils_CreateDoorForRoom(self, stmt, a, g, env, snap):
        return self._door(stmt, g("room"), "Room", a["direction"], a["alignment"], a["offset"],
                          ROOM_DOOR_EDGE, a, snap)

    def _Utils_CreateDoorOnMidpointForRoom(self, stmt, a, g, env, snap):
        return self._door(stmt, g("room"), "Room", a["direction"], None, 0, 0, a, snap)

    def _Utils_CreateHole(self, stmt, a, g, env, snap):
        _positive(("dimension", a["dimension"]))
        module, side, offset, dim = g("module"), a["direction"], a["offset"], a["dimension"]
        fixed, start, end = module.rect.side(side)
        from_start = a["alignment"] == ("west" if side in NS else "south")
        lo, hi = (start + offset, start + offset + dim) if from_start else (end - offset - dim, end - offset)
        snap.openings.append(OpeningGeom("hole", module.var, "Module", side, fixed, lo, hi, stmt.sid))
        if a["alignment"] not in (("west", "east") if side in NS else ("north", "south")):
            return [f"alignment {a['alignment']!r} is not valid on a {side} wall; measured from the "
                    f"{'east' if side in NS else 'north'} end"]
        return None


def simulate(program: Program, quirks: str | None = None) -> Snapshot:
    return Simulator(quirks).run(program)
