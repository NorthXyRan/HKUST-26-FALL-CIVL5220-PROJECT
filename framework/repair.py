"""Repair: localise failures, apply patches, search parameters, and gate every change.

The three ideas of the method each live in one function here:

* ``scope``  - dependency-aware localisation: failing constraints -> the statements that
               built the implicated entities, plus their direct anchors (one hop up).
* ``search`` - LLM-free first tier: single-argument edits from a closed vocabulary
               (enum values, numbers that appear in the brief, other variables of the same
               type), hill-climbing under the gate.
* ``gate``   - non-regression acceptance: nothing that was satisfied may break, and the
               number of hard failures must strictly drop.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Iterable

from .constraints import Constraint
from .core import Candidate, Executor, evaluate
from .dsl.ast import Ref
from .dsl.graph import DependencyGraph
from .dsl.printer import print_stmt
from .dsl.signatures import BY_ID, CORNERS, DIRECTIONS, SETS, SPLITS
from .sim import simulate


# --------------------------------------------------------------------------- gate
@dataclass(frozen=True)
class Verdict:
    accept: bool
    reason: str
    fixed: frozenset[str] = frozenset()
    broken: frozenset[str] = frozenset()


def gate(old: Candidate, new: Candidate, mode: str = "strict") -> Verdict:
    """mode="strict": ours - nothing that passed may break and failures must drop.
    mode="total":  PSDL-style - accept if the number of failures drops (trading is allowed).
    mode="none":   Text2BIM-style - accept any change."""
    fixed = frozenset(old.failing - new.failing)
    broken = frozenset(new.failing - old.failing)
    if new.lines == old.lines:
        return Verdict(False, "no change")
    if mode == "none":
        return Verdict(True, "accepted without gate", fixed, broken)
    if mode == "strict" and broken:
        return Verdict(False, f"would break {len(broken)} satisfied constraint(s): {sorted(broken)[:5]}", fixed, broken)
    if len(new.failing) >= len(old.failing):
        return Verdict(False, "no improvement", fixed, broken)
    return Verdict(True, f"fixes {len(fixed)}" + (f", breaks {len(broken)}" if broken else ""), fixed, broken)


# --------------------------------------------------------------------------- scope
def scope(c: Candidate, mode: str = "dependency") -> set[int]:
    """Editable line numbers. mode="all" allows every line (unrestricted repair)."""
    if mode == "all":
        return set(range(1, len(c.lines) + 1))
    seeds: set[str] = set()
    lines: set[int] = {i.line for i in c.issues}
    for r in c.report.hard_failed:
        seeds |= set(r.sids)
    graph = DependencyGraph(c.program)
    for sid in list(seeds):
        seeds |= graph.parents.get(sid, set())        # one hop up: the anchors it was placed against
    lines |= {ln for sid in seeds if (ln := c.line_of(sid))}
    return lines


# --------------------------------------------------------------------------- patches
PATCH_RE = re.compile(r"^\s*L(\d+)(\+?)\s*:\s*(.*)$")


def apply_patch(c: Candidate, patch: str, editable: set[int] | None) -> tuple[tuple[str, ...], list[str]]:
    """Apply a tagged patch.

        L3: <new statement>      replace line 3
        L7: DELETE               delete line 7
        L7+: <new statement>     insert after line 7 (L0+ = at the top); always allowed

    Edits to lines outside `editable` are refused and reported.
    """
    replace_: dict[int, str] = {}
    inserts: dict[int, list[str]] = {}
    refused: list[str] = []
    for raw in patch.splitlines():
        m = PATCH_RE.match(raw)
        if not m:
            continue
        n, plus, text = int(m.group(1)), m.group(2), m.group(3).strip()
        if plus:
            inserts.setdefault(n, []).append(text)
        elif not 1 <= n <= len(c.lines):
            refused.append(f"L{n}: no such line")
        elif editable is not None and n not in editable:
            refused.append(f"L{n}: read-only")
        else:
            replace_[n] = text
    out = list(inserts.get(0, []))
    for n, text in enumerate(c.lines, 1):
        new = replace_.get(n, text)
        if new.upper() != "DELETE":
            out.append(new)
        out.extend(inserts.get(n, []))
    return tuple(out), refused


# --------------------------------------------------------------------------- search
_ENUMS = {"dir": DIRECTIONS, "align": DIRECTIONS + ("none",), "corner": CORNERS, "split": SPLITS,
          "set": SETS, "bool": (True, False)}
_NUMERIC = {"offset", "dimension", "length", "width", "set_dimension"}


def numbers_in(text: str) -> list[float]:
    return sorted({float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)})


def _variants(c: Candidate, line: int, brief_numbers: list[float]) -> Iterable[tuple[str, ...]]:
    stmt = next((s for s in c.program.stmts if s.line == line and s.sig), None)
    if stmt is None:
        return
    sig = BY_ID[stmt.sig]
    types = {}
    for s in c.program.stmts:
        if s.var:
            types[s.var] = BY_ID[s.sig].returns if s.sig else "Module"
    for p in sig.params:
        value = stmt.args[p.name]
        if p.type in _ENUMS:
            options = [v for v in _ENUMS[p.type] if v != value]
        elif p.name in _NUMERIC and isinstance(value, (int, float)):
            options = [v for v in [0.0, *brief_numbers] if v != value]
        elif p.type in ("Module", "Room") and isinstance(value, Ref):
            options = [Ref(v) for v, t in types.items() if t == p.type and v != value.name
                       and c.line_of(c.program.definer(v).sid) < line]
        else:
            continue
        for option in options:
            new = replace(stmt, args={**stmt.args, p.name: option})
            lines = list(c.lines)
            lines[line - 1] = print_stmt(new)
            yield tuple(lines)
    if "length" in stmt.args and "width" in stmt.args:          # common slip: swapped dimensions
        new = replace(stmt, args={**stmt.args, "length": stmt.args["width"], "width": stmt.args["length"]})
        lines = list(c.lines)
        lines[line - 1] = print_stmt(new)
        yield tuple(lines)


def search(c: Candidate, constraints: list[Constraint], brief: str, mode: str = "dependency",
           executor: Executor = simulate, max_evals: int = 400, gate_mode: str = "strict") -> tuple[Candidate, int]:
    """Greedy best-improvement over single-argument edits within scope(c, mode). Returns (best, evals)."""
    numbers = numbers_in(brief)
    evals = 0
    improved = True
    while improved and not c.solved and evals < max_evals:
        improved = False
        best = None
        for line in sorted(scope(c, mode)):
            for lines in _variants(c, line, numbers):
                if evals >= max_evals:
                    break
                evals += 1
                new = evaluate(lines, constraints, executor)
                if gate(c, new, "total" if gate_mode == "none" else gate_mode).accept and (best is None or new.score < best.score):
                    best = new
        if best is not None:
            c, improved = best, True
    return c, evals
