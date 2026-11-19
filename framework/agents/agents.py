"""The agents. Each is a small callable with one job and one output format:

    Planner(brief)                               -> list[Constraint]     (requirement graph)
    Coder(brief, constraints)                    -> code                 (whole program)
    Rewriter(brief, candidate, constraints)      -> code                 (whole program, from feedback)
    Repairer(brief, candidate, editable)         -> patch                (tagged line edits)

LLM-backed versions take any ``LLM``; oracle versions (gold data, optionally corrupted) let the
whole pipeline - and the repair experiments - run without an API key.
"""

from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass, field, replace

from ..constraints import Constraint, derive, validate
from ..core import Candidate, extract_code
from ..dsl import parse_program, print_stmt
from ..dsl.ast import Ref
from ..dsl.signatures import BY_ID, CORNERS, DIRECTIONS
from . import prompts
from .llm import LLM, Ledger


# =========================================================================== LLM agents
@dataclass
class Planner:
    llm: LLM
    ledger: Ledger
    examples: list[tuple[str, list[Constraint]]] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)   # malformed requirements dropped last call

    def __call__(self, brief: str) -> list[Constraint]:
        reply = self.llm(prompts.planner_system(self.examples), f"Description: {brief}")
        self.ledger.add("planner", reply)
        blocks = re.findall(r"```(?:json)?\s*\n(.*?)```", reply.text, re.S)
        try:
            items = json.loads(blocks[-1] if blocks else reply.text)
        except json.JSONDecodeError:
            self.rejected = ["planner reply is not valid JSON"]
            return []
        out, self.rejected = [], []
        if not isinstance(items, list):
            self.rejected.append("planner reply must be a list")
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("args"), dict):
                self.rejected.append("planner requirement must be an object with args object")
                continue
            c = Constraint(str(item.get("type")), dict(item.get("args") or {}), cid=f"r{len(out) + 1}",
                           hard=not item.get("assumed", False), source=str(item.get("source", "")))
            if err := validate(c):
                self.rejected.append(err)
            else:
                out.append(c)
        return out


@dataclass
class Coder:
    llm: LLM
    ledger: Ledger

    def __call__(self, brief: str, constraints: list[Constraint]) -> str:
        reply = self.llm(prompts.coder_system(), prompts.coder_user(brief, constraints))
        self.ledger.add("coder", reply)
        return extract_code(reply.text)


@dataclass
class Rewriter:
    """Single-agent baseline: regenerate the whole program from verifier feedback."""
    llm: LLM
    ledger: Ledger

    def __call__(self, brief: str, cand: Candidate, constraints: list[Constraint]) -> str:
        reply = self.llm(prompts.coder_system(),
                         prompts.rewriter_user(brief, cand.code, cand.report.feedback(), constraints))
        self.ledger.add("rewriter", reply)
        return extract_code(reply.text)


@dataclass
class Repairer:
    llm: LLM
    ledger: Ledger
    constraints: list[Constraint] = field(default_factory=list)

    def __call__(self, brief: str, cand: Candidate, editable: set[int] | None) -> str:
        reply = self.llm(prompts.repairer_system(),
                         prompts.repairer_user(brief, cand.tagged(editable), cand.report.feedback(), self.constraints))
        self.ledger.add("repairer", reply)
        return extract_code(reply.text)


# =========================================================================== oracles (no API)
@dataclass
class GoldPlanner:
    """Returns the requirement graph derived from the gold program (upper bound for planning)."""
    gold: dict[str, str]                      # brief -> gold code

    def __call__(self, brief: str) -> list[Constraint]:
        program, _ = parse_program(self.gold[brief])
        return derive(program)


@dataclass
class OracleCoder:
    """Gold code with `k` injected errors (k=0: perfect coder). Deterministic per (seed, brief)."""
    gold: dict[str, str]
    k: int = 0
    seed: int = 0

    def __call__(self, brief: str, constraints: list[Constraint]) -> str:
        return corrupt(self.gold[brief], self.k, random.Random(f"{self.seed}:{brief}"))


# =========================================================================== error injection
def corrupt(code: str, k: int, rng: random.Random) -> str:
    """Inject k realistic single-statement errors (the error kinds Text2MBL reports):
    wrong enum value, wrong number, wrong anchor variable, swapped dimensions, missing statement."""
    program, _ = parse_program(code)
    lines = [print_stmt(s) for s in program.stmts]
    for _ in range(k):
        stmts = [s for s in parse_program("\n".join(lines))[0].stmts if s.sig]
        if not stmts:
            break
        stmt = rng.choice(stmts)
        ops = []
        args = stmt.args
        for name, value in args.items():
            ptype = BY_ID[stmt.sig].param(name).type
            if ptype == "dir":
                ops.append(lambda n=name, v=value: {n: rng.choice([d for d in DIRECTIONS if d != v])})
            elif ptype == "corner":
                ops.append(lambda n=name, v=value: {n: rng.choice([d for d in CORNERS if d != v])})
            elif ptype == "align" and value != "none":
                ops.append(lambda n=name, v=value: {n: rng.choice([d for d in DIRECTIONS + ("none",) if d != v])})
            elif ptype == "num" and name in ("length", "width", "dimension", "offset") and value:
                ops.append(lambda n=name, v=value: {n: round(v * rng.choice([0.5, 0.8, 1.25, 1.5]))})
            elif ptype in ("Module", "Room"):
                others = [s.var for s in stmts if s.var and s.var != value.name and BY_ID[s.sig].returns == ptype
                          and s.line < stmt.line]
                if others:
                    ops.append(lambda n=name, o=others: {n: Ref(rng.choice(o))})
        if "length" in args and "width" in args and args["length"] != args["width"]:
            ops.append(lambda: {"length": args["width"], "width": args["length"]})
        if not stmt.var and len(stmts) > 3:
            ops.append(lambda: None)                         # drop a door / hole statement
        if not ops:
            continue
        change = rng.choice(ops)()
        idx = stmt.line - 1
        if change is None:
            lines.pop(idx)
        else:
            lines[idx] = print_stmt(replace(stmt, args={**args, **change}))
    return "\n".join(lines)
