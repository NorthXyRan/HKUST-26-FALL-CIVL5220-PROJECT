"""The one state type every agent reads and writes.

A ``Candidate`` is a program together with everything deterministic we know about it:
how it parsed, what it built, and which constraints it satisfies.  ``evaluate`` is the
only way to make one, so every candidate in a run is judged identically.

Statements are addressed by line tags ``L1, L2, ...`` (one statement per line in canonical
form), so the Repairer can refer to and patch individual statements, including ones that
failed to parse.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Iterable

from .constraints import Constraint, Report, Result, verify
from .dsl import ParseIssue, Program, parse_program
from .dsl.parser import split_statements
from .sim import Snapshot, simulate

Executor = Callable[[Program], Snapshot]


@dataclass(frozen=True)
class Candidate:
    lines: tuple[str, ...]
    program: Program
    issues: tuple[ParseIssue, ...]
    snapshot: Snapshot
    report: Report

    @property
    def code(self) -> str:
        return "\n".join(self.lines)

    @property
    def failing(self) -> set[str]:
        return self.report.failed_ids()

    @property
    def solved(self) -> bool:
        return self.report.solved

    @property
    def score(self) -> tuple[int, float]:
        """Lower is better: (#hard failures, total finite residual)."""
        fails = self.report.hard_failed
        return len(fails), sum(r.residual for r in fails if math.isfinite(r.residual))

    def line_of(self, sid: str) -> int | None:
        for stmt in self.program.stmts:
            if stmt.sid == sid:
                return stmt.line
        return None

    def tagged(self, editable: set[int] | None = None) -> str:
        """Program listing with line tags; lines outside `editable` are marked read-only."""
        bad = {i.line: i for i in self.issues}
        out = []
        for n, text in enumerate(self.lines, 1):
            lock = "" if editable is None or n in editable else "  // read-only"
            err = f"  // PARSE ERROR: {bad[n].message}" if n in bad else ""
            out.append(f"L{n}: {text}{lock}{err}")
        return "\n".join(out)


def canonical_lines(code: str) -> tuple[str, ...]:
    return tuple(text for _, text in split_statements(extract_code(code)))


def extract_code(text: str) -> str:
    """Take the last ```csharp / ``` block from an LLM reply, or the text itself."""
    import re
    blocks = re.findall(r"```(?:csharp|cs|c#)?\s*\n(.*?)```", text, re.S | re.I)
    return blocks[-1] if blocks else text


def evaluate(code: str | Iterable[str], constraints: Iterable[Constraint],
             executor: Executor = simulate) -> Candidate:
    lines = canonical_lines(code) if isinstance(code, str) else tuple(code)
    program, issues = parse_program("\n".join(lines))
    snapshot = executor(program)
    parse_failures = [Result(f"wf:parses:L{i.line}", "parses", False, True,
                             f"L{i.line} does not parse ({i.kind}): {i.message}", math.inf, (), ())
                      for i in issues]
    report = verify(snapshot, constraints, extra=parse_failures)
    return Candidate(lines, program, tuple(issues), snapshot, report)
