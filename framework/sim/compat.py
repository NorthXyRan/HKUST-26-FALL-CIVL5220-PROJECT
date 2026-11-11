"""Conversion between snapshots and Text2MBL's ``coordinate`` strings.

Format (one item per line):
    MODULE:
    [Module 1|x coordinate=0|y coordinate=0|length=5655.0|width=2710.0]
    UNIT:
    [...]
    ROOM:
    [...]
"""

from __future__ import annotations

import re
from collections import Counter

from .snapshot import Snapshot

Item = tuple[str, float, float, float, float]   # name, x, y, length, width
SECTIONS = ("MODULE", "UNIT", "ROOM")
ITEM_RE = re.compile(r"\[(.*)\|x coordinate=([^|]+)\|y coordinate=([^|]+)\|length=([^|]+)\|width=([^\]]+)\]")


def snapshot_items(snap: Snapshot) -> dict[str, list[Item]]:
    def item(name, r):
        return (name, r.x, r.y, r.length, r.width)
    return {"MODULE": [item(m.name, m.rect) for m in snap.modules],
            "UNIT": [item(u.name, u.rect) for u in snap.units],
            "ROOM": [item(r.name, r.rect) for r in snap.rooms]}


def parse_coordinate_string(text: str) -> dict[str, list[Item]]:
    out: dict[str, list[Item]] = {s: [] for s in SECTIONS}
    section = None
    for line in text.splitlines():
        line = line.strip()
        if line.rstrip(":") in SECTIONS:
            section = line.rstrip(":")
            continue
        m = ITEM_RE.fullmatch(line)
        if m and section:
            name, *nums = m.groups()
            out[section].append((name, *(float(v) for v in nums)))
    return out


def to_coordinate_string(snap: Snapshot) -> str:
    def num(v: float) -> str:
        return str(float(v))
    lines = []
    for section, items in snapshot_items(snap).items():
        lines.append(f"{section}:")
        for name, x, y, length, width in items:
            lines.append(f"[{name}|x coordinate={num(x)}|y coordinate={num(y)}|length={num(length)}|width={num(width)}]")
    return "\n".join(lines)


def compare_items(pred: dict[str, list[Item]], gold: dict[str, list[Item]], tol: float = 1e-6) -> list[str]:
    """Differences between two coordinate sets, matched per section as multisets."""
    def key(item: Item) -> tuple:
        return (item[0].lower(), *(round(v / tol) * tol for v in item[1:]))
    problems = []
    for section in SECTIONS:
        p, g = Counter(map(key, pred.get(section, []))), Counter(map(key, gold.get(section, [])))
        for k in (g - p):
            problems.append(f"{section} missing/different: {k}")
        for k in (p - g):
            problems.append(f"{section} extra/different: {k}")
    return problems
