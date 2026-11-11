"""One loop, many methods.

    plan  ->  code  ->  [ search  ->  repair  ->  gate ] x rounds

Every method in the paper is a ``Strategy`` (a handful of switches) over this loop, so
baselines and ablations differ only in configuration, never in plumbing:

    one_shot       Coder once.
    single_agent   Coder, then rewrite the whole program from verifier feedback (no gate).
    unrestricted   Planner + Coder + Repairer patching anything, every patch kept (Text2BIM-style).
    ours           Planner + Coder + dependency-scoped search and patches + non-regression gate.
    ours-no_*      ours with one component switched off (ablations).
    search_only    ours without any repair LLM (deterministic tier only).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable

from .constraints import Constraint
from .core import Candidate, Executor, canonical_lines, evaluate
from .repair import apply_patch, gate, scope, search
from .sim import simulate


@dataclass(frozen=True)
class Strategy:
    name: str
    plan: bool = True            # run the Planner (else only well-formedness is checked at run time)
    repair: str = "patch"        # "none" | "rewrite" (whole program) | "patch" (tagged line edits)
    scope: str = "dependency"    # "dependency" | "all": which lines a repair may change
    gate: str = "strict"         # "strict" (no regressions) | "total" (fewer failures) | "none"
    search: bool = True          # deterministic parameter search before asking the LLM
    rounds: int = 3


OURS = Strategy("ours")
PRESETS: dict[str, Strategy] = {s.name: s for s in [
    Strategy("one_shot", plan=False, repair="none", search=False),
    Strategy("single_agent", plan=False, repair="rewrite", scope="all", gate="none", search=False),
    Strategy("unrestricted", repair="patch", scope="all", gate="none", search=False),
    OURS,
    replace(OURS, name="ours-no_gate", gate="none"),
    replace(OURS, name="ours-no_scope", scope="all"),
    replace(OURS, name="ours-no_search", search=False),
    replace(OURS, name="ours-no_plan", plan=False),
    replace(OURS, name="search_only", repair="none"),
    replace(OURS, name="search_only-no_gate", repair="none", gate="total"),
    replace(OURS, name="search_only-no_scope", repair="none", scope="all"),
]}


@dataclass
class Team:
    coder: Callable[[str, list[Constraint]], str]
    planner: Callable[[str], list[Constraint]] | None = None
    rewriter: Callable | None = None
    repairer: Callable | None = None


@dataclass
class Outcome:
    final: Candidate
    constraints: list[Constraint]
    history: list[Candidate]                     # every accepted state, in order
    trace: list[dict] = field(default_factory=list)
    sim_evals: int = 0


def _brief(c: Candidate) -> dict:
    return {"lines": len(c.lines), "failing": len(c.failing), "solved": c.solved}


def solve(brief: str, team: Team, strategy: Strategy, executor: Executor = simulate) -> Outcome:
    constraints = team.planner(brief) if strategy.plan and team.planner else []
    cand = evaluate(team.coder(brief, constraints), constraints, executor)
    out = Outcome(cand, constraints, [cand], [{"step": "code", **_brief(cand)}])

    def accept(new: Candidate, step: str, rnd: int, **info) -> None:
        nonlocal cand
        verdict = gate(cand, new, strategy.gate)
        out.trace.append({"step": step, "round": rnd, "accepted": verdict.accept, "reason": verdict.reason,
                          **_brief(new), **info})
        if verdict.accept:
            cand = new
            out.history.append(new)

    for rnd in range(1, strategy.rounds + 1):
        if cand.solved:
            break
        if strategy.search:
            found, n = search(cand, constraints, brief, strategy.scope, executor, gate_mode=strategy.gate)
            out.sim_evals += n
            if found is not cand:
                out.trace.append({"step": "search", "round": rnd, "accepted": True, "evals": n, **_brief(found)})
                cand = found
                out.history.append(found)
            if cand.solved:
                break
        if strategy.repair == "none":
            break                                   # search alone runs to its own fixed point
        if strategy.repair == "rewrite":
            accept(evaluate(team.rewriter(brief, cand, constraints), constraints, executor), "rewrite", rnd)
        else:
            editable = scope(cand, strategy.scope)
            lines, refused = apply_patch(cand, team.repairer(brief, cand, editable), editable)
            accept(evaluate(lines, constraints, executor), "patch", rnd,
                   editable=len(editable), refused=len(refused))
    out.final = cand
    return out


def rejudge(outcome: Outcome, constraints: list[Constraint], executor: Executor = simulate) -> list[Candidate]:
    """Re-evaluate every accepted state against other constraints (e.g. the gold requirement graph)."""
    return [evaluate(c.lines, constraints, executor) for c in outcome.history]


__all__ = ["Strategy", "PRESETS", "OURS", "Team", "Outcome", "solve", "rejudge", "canonical_lines"]
