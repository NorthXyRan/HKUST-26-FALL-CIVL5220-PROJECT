"""Prompts. The API reference comes from Text2MBL's own GPT prompt (prompts/text2mbl_coder.txt,
from CI3LAB/Text2MBL Data_and_code/gpt/prompt_answer_name.txt) so our one-shot baseline is
comparable with their reported gpt-4.1 numbers; the constraint catalogue is generated from
the constraint registry, so the Planner always sees exactly what the Verifier can check."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from ..constraints import REGISTRY, Constraint

PROMPTS = Path(__file__).parent / "prompts"


@lru_cache
def text2mbl_prompt() -> str:
    text = (PROMPTS / "text2mbl_coder.txt").read_text()
    return text[: text.rindex("# Input Textual Description")].rstrip()


@lru_cache
def api_reference() -> str:
    text = text2mbl_prompt()
    return text[text.index("# Core Classes and Functions"): text.index("# Task Requirements")].rstrip()


def coder_system() -> str:
    return text2mbl_prompt() + "\n\nReply with exactly one ```csharp code block."


def coder_user(brief: str, constraints: list[Constraint] | None = None) -> str:
    msg = f"# Input Textual Description\n{brief}"
    if constraints:
        msg += "\n\n# Requirements extracted from the description (all must hold)\n" + format_constraints(constraints)
    return msg


def rewriter_user(brief: str, code: str, feedback: str, constraints: list[Constraint] | None = None) -> str:
    return (coder_user(brief, constraints)
            + f"\n\n# Your previous code\n```csharp\n{code}\n```"
            + f"\n\n# Problems found by executing and checking it\n{feedback}"
            + "\n\nWrite the complete corrected program.")


REPAIRER_SYSTEM = """You repair C# programs that build modular building layouts with the API below.

{api}

# How to answer
You see the program with line tags (L1, L2, ...) and a list of failed checks.
Reply with a patch, one edit per line, inside one ``` block:
  L3: <replacement statement>     replace line 3
  L7: DELETE                      delete line 7
  L7+: <new statement>            insert a new statement after line 7 (L0+ inserts at the top)
Lines marked "read-only" must not be replaced or deleted; you may still insert new lines.
Change as little as possible: fix the failed checks without disturbing anything else.
Keep the named-argument style of the existing code."""


def repairer_system() -> str:
    return REPAIRER_SYSTEM.format(api=api_reference())


def repairer_user(brief: str, tagged_program: str, feedback: str, constraints: list[Constraint] = ()) -> str:
    return (coder_user(brief, constraints) + f"\n\n# Program\n{tagged_program}\n\n# Failed checks\n{feedback}\n\n"
            "Reply with the patch only.")


PLANNER_SYSTEM = """You turn a textual description of a modular (MiC) housing layout into a list of
checkable requirements. Units: millimetres; x = east, y = north; "length" = east-west extent,
"width" = north-south extent. Name entities exactly as the description does ("Module 1",
"Bedroom 2", "Unit"); when a module is split, its parts are named "<Module> North/South/East/West"
(e.g. "Module 4 North"). If the description does not name a unit, there is one unit called "Unit".

# Requirement types
{catalogue}

# Output
Reply with one ```json block: a list of objects {{"type": ..., "args": {{...}}, "source": "<quoted phrase>"}}.
State only what the description says or directly implies; mark anything you had to assume with
"assumed": true. Do not add requirements about walls, materials or heights."""


def constraint_catalogue() -> str:
    lines = []
    for ct in REGISTRY.values():
        if not ct.wellformed:
            lines.append(f"- {ct.signature()}\n    {' '.join(ct.doc.split())}")
    return "\n".join(lines)


def planner_system(examples: list[tuple[str, list[Constraint]]] = ()) -> str:
    text = PLANNER_SYSTEM.format(catalogue=constraint_catalogue())
    for i, (brief, cons) in enumerate(examples, 1):
        payload = [{"type": c.type, "args": c.args} for c in cons]
        text += f"\n\n# Example {i}\nDescription: {brief}\n```json\n{json.dumps(payload, indent=1)}\n```"
    return text


def format_constraints(constraints: list[Constraint]) -> str:
    return "\n".join(f"- [{c.cid}] {c.describe()}" for c in constraints)
