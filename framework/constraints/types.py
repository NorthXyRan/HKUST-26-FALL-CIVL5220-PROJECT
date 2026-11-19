"""Constraint types for MiC layouts.

Conventions shared with the Text2MBL API: millimetres; x = east, y = north; "length" is the
x extent and "width" the y extent; offsets on placements are signed (+east / +north).
Every check is geometric (it looks at the snapshot, not at the code), so two different
programs that build the same layout satisfy the same constraints.
"""

from __future__ import annotations

import math
from itertools import combinations

from ..dsl.signatures import DOOR_WIDTH, MODULE_DOOR_EDGE, ROOM_DOOR_EDGE
from ..sim.simulator import _corner_rect, _place_next_to, _strip
from ..sim.snapshot import Rect
from .core import DOOR_TOL, TOL, Check, World, constraint, fmt_rect, missing, norm, rect_residual

NS = ("north", "south")


def _placed(actual: Rect, expected: Rect, what: str) -> Check:
    res = rect_residual(actual, expected)
    if res <= TOL:
        return Check(True, residual=res)
    return Check(False, f"{what} is at {fmt_rect(actual)}, expected {fmt_rect(expected)}", res)


# =========================================================================== modules
@constraint(entities=("module",))
def module_size(w: World, module: str, length: float, width: float) -> Check:
    """Module `module` measures `length` (east-west) by `width` (north-south) mm."""
    m = w.module(module)
    if m is None:
        return missing("module", module)
    res = max(abs(m.rect.length - length), abs(m.rect.width - width))
    ok = res <= TOL
    return Check(ok, "" if ok else f"size is {m.rect.length:g}x{m.rect.width:g}, expected {length:g}x{width:g}", res)


@constraint(entities=("module", "anchor"))
def module_beside(w: World, module: str, anchor: str, direction: str, alignment: str = "none",
                  offset: float = 0) -> Check:
    """Module `module` lies directly on the `direction` side of module `anchor`, with the
    `alignment` edges flush (west/east for north/south placements, south/north for east/west;
    "none" = west or south), shifted by signed `offset` mm (+east/+north) along that edge.
    Uses `module`'s actual size, so a wrong size is reported by module_size, not here."""
    m, a = w.module(module), w.module(anchor)
    if m is None or a is None:
        return missing("module", module if m is None else anchor)
    expected, _ = _place_next_to(a.rect, direction, m.rect.length, m.rect.width, alignment, "none", offset)
    return _placed(m.rect, expected, f"module {module!r}")


@constraint(entities=("module",))
def module_split(w: World, module: str, direction: str, ratio: float) -> Check:
    """Module `module` is split `direction` ("north-south" = by a north-south wall into west/east
    parts; "west-east" = into north/south parts) with the first part taking `ratio`."""
    m = w.module(module)
    if m is None:
        return missing("module", module)
    r = m.rect
    if direction == "north-south":
        first = Rect(r.x, r.y, r.length * ratio, r.width)
        parts = [first, Rect(first.x2, r.y, r.length - first.length, r.width)]
    else:
        first = Rect(r.x, r.y2 - r.width * ratio, r.length, r.width * ratio)
        parts = [first, Rect(r.x, r.y, r.length, r.width - first.width)]
    live = [x.rect for x in w.snap.live_modules()]
    found = [any(rect_residual(lr, p) <= TOL for lr in live) for p in parts]
    ok = all(found) and m.superseded
    return Check(ok, "" if ok else f"module {module!r} is not split {direction} at ratio {ratio:g}",
                 0 if ok else math.inf)


@constraint(entities=("modules",))
def modules_merged(w: World, modules: list) -> Check:
    """The listed modules are merged into one open space (walls between them removed)."""
    wanted = {norm(n) for n in modules}
    for group in w.snap.merges:
        names = {norm(w.name_of(v) or v) for v in group}
        if wanted <= names:
            return Check(True)
    return Check(False, f"modules {sorted(modules)} are not merged", math.inf)


# =========================================================================== units
@constraint(entities=("unit",))
def unit_modules(w: World, unit: str, modules: list) -> Check:
    """Unit `unit` consists of exactly the listed modules."""
    u = w.unit(unit)
    if u is None:
        return missing("unit", unit)
    have = {norm(w.name_of(v) or v) for v in u.modules}
    want = {norm(n) for n in modules}
    ok = have == want
    return Check(ok, "" if ok else f"has modules {sorted(have)}, expected {sorted(want)}",
                 0 if ok else len(have ^ want), subjects=tuple(modules))


@constraint(entities=("unit", "module"))
def unit_strip(w: World, unit: str, module: str, direction: str, depth: float) -> Check:
    """Unit `unit` includes the strip of depth `depth` mm on the `direction` side of module `module`."""
    u, m = w.unit(unit), w.module(module)
    if u is None or m is None:
        return missing("unit" if u is None else "module", unit if u is None else module)
    expected = _strip(m.rect, direction, depth)
    res = min((rect_residual(p, expected) for p in u.parts), default=math.inf)
    ok = res <= TOL
    return Check(ok, "" if ok else f"does not contain the {direction} {depth:g} mm strip of {module!r} {fmt_rect(expected)}", res)


# =========================================================================== rooms
def _host_rect(w: World, host: str) -> Rect | None:
    h = w.host(host)
    return h.rect if h else None


def _room_and_host(w: World, room: str, host: str):
    r = w.room(room)
    if r is None:
        return None, None, missing("room", room)
    h = _host_rect(w, host)
    if h is None:
        return None, None, missing("module or unit", host)
    return r, h, None


@constraint(entities=("room", "host"))
def room_whole(w: World, room: str, host: str) -> Check:
    """Room `room` fills the whole of module or unit `host`."""
    r, h, err = _room_and_host(w, room, host)
    return err or _placed(r.rect, h, f"room {room!r}")


@constraint(entities=("room", "host"))
def room_remainder(w: World, room: str, host: str) -> Check:
    """Room `room` takes whatever is left of module or unit `host` after its other rooms."""
    r, h, err = _room_and_host(w, room, host)
    if err:
        return err
    if r.kind != "remainder":
        return Check(False, f"room {room!r} is a fixed room, expected the remainder of {host!r}", math.inf)
    return _placed(r.rect, h, f"room {room!r}")


@constraint(entities=("room", "host"))
def room_strip(w: World, room: str, host: str, direction: str, depth: float) -> Check:
    """Room `room` is the full-width strip of depth `depth` mm on the `direction` side of `host`."""
    r, h, err = _room_and_host(w, room, host)
    return err or _placed(r.rect, _strip(h, direction, depth), f"room {room!r}")


@constraint(entities=("room", "host"))
def room_corner(w: World, room: str, host: str, corner: str, length: float, width: float,
                offset_direction: str = "none", offset: float = 0) -> Check:
    """Room `room` is a `length` x `width` mm rectangle in the `corner` corner of `host`,
    optionally moved `offset` mm towards `offset_direction` (away from the corner)."""
    r, h, err = _room_and_host(w, room, host)
    if err:
        return err
    expected, _ = _corner_rect(h, corner, length, width, offset_direction, offset)
    return _placed(r.rect, expected, f"room {room!r}")


@constraint(entities=("room", "anchor"))
def room_beside(w: World, room: str, anchor: str, direction: str, length: float, width: float,
                alignment: str = "none", offset: float = 0) -> Check:
    """Room `room` (`length` x `width` mm) lies directly on the `direction` side of room `anchor`,
    `alignment` edges flush, shifted by signed `offset` mm."""
    r, a = w.room(room), w.room(anchor)
    if r is None or a is None:
        return missing("room", room if r is None else anchor)
    expected, _ = _place_next_to(a.rect, direction, length, width, alignment, "none", offset)
    return _placed(r.rect, expected, f"room {room!r}")


@constraint(entities=("room",))
def room_center(w: World, room: str, x: float, y: float, length: float, width: float) -> Check:
    """Room `room` is a `length` x `width` mm rectangle centred at (`x`, `y`)."""
    r = w.room(room)
    if r is None:
        return missing("room", room)
    return _placed(r.rect, Rect(x - length / 2, y - width / 2, length, width), f"room {room!r}")


# =========================================================================== openings
def _openings_on(w: World, kind: str, rect: Rect, side: str):
    fixed, start, end = rect.side(side)
    axis_ns = side in NS
    for o in w.snap.openings:
        if o.kind == kind and (o.side in NS) == axis_ns and abs(o.fixed - fixed) <= TOL:
            yield o, start, end


@constraint(entities=("host",))
def door(w: World, host: str, side: str, alignment: str = "none", offset: float = 0) -> Check:
    """A door on the `side` wall of room or module `host`, `offset` mm from the `alignment` end of
    that wall ("none" = centred). Same convention as Utils.CreateDoorFor{Room,Module}."""
    obj = w.room(host) or w.module(host)
    if obj is None:
        return missing("room or module", host)
    fixed, start, end = obj.rect.side(side)
    edge = ROOM_DOOR_EDGE if w.room(host) is not None else MODULE_DOOR_EDGE
    first, last = ("west", "east") if side in NS else ("south", "north")
    expected = start + offset + edge if alignment == first else end - offset - edge if alignment == last else (start + end) / 2
    best = min((abs((o.start + o.end) / 2 - expected) for o, *_ in _openings_on(w, "door", obj.rect, side)),
               default=math.inf)
    ok = best <= DOOR_TOL
    where = "centred" if alignment not in (first, last) else f"{offset:g} mm from the {alignment} end"
    return Check(ok, "" if ok else f"no door on the {side} wall of {host!r} {where}"
                 + ("" if best == math.inf else f" (nearest is {best:.0f} mm away)"), best)


@constraint(entities=("module",))
def hole(w: World, module: str, side: str, alignment: str, offset: float, width: float) -> Check:
    """An open passage `width` mm wide in the `side` wall of module `module`, starting `offset` mm
    from the `alignment` end. Same convention as Utils.CreateHole."""
    m = w.module(module)
    if m is None:
        return missing("module", module)
    fixed, start, end = m.rect.side(side)
    from_start = alignment == ("west" if side in NS else "south")
    lo = start + offset if from_start else end - offset - width
    best = min((max(abs(o.start - lo), abs(o.end - (lo + width)))
                for o, *_ in _openings_on(w, "hole", m.rect, side)), default=math.inf)
    ok = best <= TOL
    return Check(ok, "" if ok else f"no {width:g} mm passage in the {side} wall of {module!r} {offset:g} mm from the {alignment} end", best)


# =========================================================================== relaxed (vague briefs)
# Used when a brief names something without measuring it ("Bathroom is within Module 1",
# "there is a door on the south wall"), e.g. the deliberately incomplete d2 descriptions.

@constraint(entities=("room", "host"))
def room_in(w: World, room: str, host: str = "") -> Check:
    """Room `room` exists and lies inside module or unit `host` (any position or size); with no host,
    the room only has to exist."""
    r = w.room(room)
    if r is None:
        return missing("room", room)
    if not host:
        return Check(True)
    h = w.module(host) or w.unit(host)
    if h is None:
        return missing("module or unit", host)
    if r.kind != "rect":
        # whole / remainder rooms are their host region (reported as a bounding box): check membership
        own = {r.unit, r.module} - {None}
        ok = h.var in own or (r.module is not None and h.var in {u.var for u in w.snap.units if r.module in u.modules})
        return Check(ok, "" if ok else f"room {room!r} belongs to {sorted(w.name_of(v) for v in own)}, not {host!r}",
                     0 if ok else math.inf)
    regions = list(h.parts) if hasattr(h, "parts") else [h.rect]
    outside = r.rect.area - sum(r.rect.overlap_area(p) for p in regions)
    ok = outside <= TOL * 1000
    return Check(ok, "" if ok else f"room {room!r} {fmt_rect(r.rect)} is not inside {host!r}", outside)


@constraint(entities=("host",))
def door_on(w: World, host: str, side: str) -> Check:
    """Some door on the `side` wall of room or module `host` (any position)."""
    obj = w.room(host) or w.module(host)
    if obj is None:
        return missing("room or module", host)
    _, start, end = obj.rect.side(side)
    ok = any(o.start >= start - DOOR_TOL and o.end <= end + DOOR_TOL for o, *_ in _openings_on(w, "door", obj.rect, side))
    return Check(ok, "" if ok else f"no door on the {side} wall of {host!r}", 0 if ok else math.inf)


@constraint(entities=("module",))
def hole_on(w: World, module: str, side: str) -> Check:
    """Some open passage in the `side` wall of module `module` (any position or width)."""
    m = w.module(module)
    if m is None:
        return missing("module", module)
    _, start, end = m.rect.side(side)
    ok = any(o.start >= start - TOL and o.end <= end + TOL for o, *_ in _openings_on(w, "hole", m.rect, side))
    return Check(ok, "" if ok else f"no passage in the {side} wall of {module!r}", 0 if ok else math.inf)


# =========================================================================== well-formedness
def _regions(w: World, r) -> list[Rect]:
    """Actual region of a room: a whole-unit room is the union of the unit's parts."""
    if r.kind == "whole" and not r.module:
        unit = w.by_var(r.unit)
        return list(unit.parts) if unit else [r.rect]
    return [r.rect]


# These take no arguments and yield one Check per violation. They apply to every program.

@constraint(wellformed=True)
def executes(w: World):
    """Every statement runs."""
    for d in w.snap.diagnostics:
        if d.level == "error":
            yield Check(False, f"statement {d.sid} failed: {d.message}", math.inf, sids=(d.sid,))


@constraint(wellformed=True)
def modules_disjoint(w: World):
    """Modules do not overlap."""
    for a, b in combinations(w.snap.live_modules(), 2):
        area = a.rect.overlap_area(b.rect)
        if area > TOL * 1000:
            yield Check(False, f"modules {a.name!r} and {b.name!r} overlap by {area / 1e6:.2f} m²", area,
                        subjects=(a.name, b.name))


@constraint(wellformed=True)
def rooms_disjoint(w: World):
    """Rooms do not overlap each other ("remainder" rooms are excluded: they are what is left)."""
    rooms = [r for r in w.snap.rooms if r.kind != "remainder"]
    for a, b in combinations(rooms, 2):
        area = sum(pa.overlap_area(pb) for pa in _regions(w, a) for pb in _regions(w, b))
        if area > TOL * 1000:
            yield Check(False, f"rooms {a.name!r} and {b.name!r} overlap by {area / 1e6:.2f} m²", area,
                        subjects=(a.name, b.name))


@constraint(wellformed=True)
def rooms_inside(w: World):
    """Every room lies inside its module, or inside the modules of its unit."""
    for r in w.snap.rooms:
        if r.kind != "rect":
            continue          # whole / remainder rooms are their host by definition
        if r.module:
            host = w.by_var(r.module)
            regions = [host.rect] if host else []
        else:
            unit = w.by_var(r.unit)
            regions = unit.parts if unit else []
        covered = sum(r.rect.overlap_area(p) for p in regions)
        outside = r.rect.area - covered
        if outside > TOL * 1000:
            yield Check(False, f"room {r.name!r} {fmt_rect(r.rect)} extends {outside / 1e6:.2f} m² outside its host",
                        outside, subjects=(r.name,))


@constraint(wellformed=True)
def openings_on_wall(w: World):
    """Doors and passages lie within the wall they are placed on."""
    for o in w.snap.openings:
        host = w.by_var(o.host)
        if host is None:
            continue
        _, start, end = host.rect.side(o.side)
        over = max(start - o.start, o.end - end, 0)
        if over > TOL:
            yield Check(False, f"{o.kind} on the {o.side} wall of {host.name!r} sticks out of the wall by {over:.0f} mm",
                        over, subjects=(host.name,), sids=(o.sid,))
