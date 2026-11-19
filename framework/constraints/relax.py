"""Omission-aware gold: what a deliberately incomplete brief (d2) still requires.

A d2 record lists, under ``extras.omitted``, the gold constraints whose details its brief leaves
out. The brief still *names* those things ("Bathroom is within Module 1", "a door on the south
wall"), so each omitted constraint is replaced by its relaxed form rather than dropped:

    room_* (placement/size)   -> room_in(room, host)
    door  (position)          -> door_on(host, side)
    hole  (position/width)    -> hole_on(module, side)
    anything else             -> dropped (not stated at all)
"""

from __future__ import annotations

import json

from .core import Constraint


def _key(type_: str, args: dict) -> tuple[str, str]:
    return type_, json.dumps(args, sort_keys=True)


def relax_one(c: Constraint) -> Constraint | None:
    a = c.args
    if c.type.startswith("room_") and c.type != "room_in" and "room" in a:
        return Constraint("room_in", {"room": a["room"], "host": a.get("host", "")}, f"{c.cid}~", c.hard, c.source)
    if c.type == "door":
        return Constraint("door_on", {"host": a["host"], "side": a["side"]}, f"{c.cid}~", c.hard, c.source)
    if c.type == "hole":
        return Constraint("hole_on", {"module": a["module"], "side": a["side"]}, f"{c.cid}~", c.hard, c.source)
    return None


def apply_omissions(constraints: list[Constraint], omitted: list[dict] | None) -> list[Constraint]:
    """Replace omitted gold constraints (matched by type + args) by their relaxed forms."""
    if not omitted:
        return list(constraints)
    gone = {_key(o["type"], o.get("args", {})) for o in omitted}
    out: list[Constraint] = []
    for c in constraints:
        if _key(c.type, c.args) not in gone:
            out.append(c)
        elif (r := relax_one(c)) is not None:
            out.append(r)
    return out
