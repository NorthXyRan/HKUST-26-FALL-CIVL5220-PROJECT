import json

from framework.agents import Coder, Ledger, Planner, Repairer, Reply
from framework.constraints import Constraint, derive, validate, verify
from framework.core import evaluate
from framework.dsl import parse_program
from framework.orchestrator import PRESETS, Team, solve
from framework.repair import apply_patch, gate, scope, search
from framework.sim import simulate

GOLD = """Module module_1 = new Module(name: "Module 1", point: initial_point, length: 5000, width: 3000);
Module module_2 = new Module(name: "Module 2", module: module_1, direction: "north", length: 4000, width: 2500, alignment: "east", offset_direction: "none", offset: 0);
Unit unit = new Unit(name: "Unit", modules: new List<Module> { module_1, module_2 });
Room living_room = new Room(name: "Living Room", module: module_1, unit: unit, regular: true);
Room bathroom = new Room(name: "Bathroom", module: module_2, unit: unit, direction: "west", dimension: 1700, open: false);
Room bedroom = new Room(name: "Bedroom", module: module_2, unit: unit, regular: false);
Utils.CreateDoorForRoom(room: bathroom, direction: "east", alignment: "south", offset: 0, set: "none", set_dimension: 0);"""
BRIEF = "Module 1 is 5000 by 3000; Module 2 (4000 by 2500) is north of it, aligned east. Bathroom 1700 on the west of Module 2."
CONS = derive(parse_program(GOLD)[0])


def bad(old: str, new: str) -> str:
    assert old in GOLD
    return GOLD.replace(old, new, 1)


# --------------------------------------------------------------------------- verifier
def test_gold_satisfies_its_own_constraints():
    c = evaluate(GOLD, CONS)
    assert c.solved and not c.report.failed
    assert {x.type for x in CONS} >= {"module_size", "module_beside", "unit_modules", "room_whole",
                                      "room_strip", "room_remainder", "door"}


def test_wrong_alignment_is_localised():
    c = evaluate(bad('alignment: "east"', 'alignment: "west"'), CONS)
    failed = c.report.hard_failed
    assert [r.type for r in failed] == ["module_beside"]          # sizes and rooms-in-module still hold
    assert c.line_of("s2") in scope(c)


def test_validate_rejects_unknown_types_and_args():
    assert validate(Constraint("module_size", {"module": "M", "length": 1, "width": 2})) is None
    assert "unknown constraint" in validate(Constraint("teleport", {}))
    assert "unknown arguments" in validate(Constraint("module_size", {"module": "M", "length": 1, "width": 2, "x": 0}))


def test_wellformed_rules():
    base = 'Module a = new Module("A", initial_point, 3000, 3000);\n'
    touching = base + 'Module b = new Module("B", new UV(3000, 0), 3000, 3000);'
    assert verify(simulate(parse_program(touching)[0]), []).failed == []
    overlapping = base + ('Module b = new Module("B", new UV(2000, 1000), 3000, 3000);\n'
                          'Unit u = new Unit("U", new List<Module> { a });\n'
                          'Room r = new Room(name: "R", module: a, unit: u, corner: "northeast", length: 4000, width: 1000, '
                          'offset_direction: "none", offset: 0, open: false);\n'
                          'Utils.CreateDoorForModule(module: a, direction: "south", alignment: "west", offset: 2900, set: "none", set_dimension: 0);')
    failed = verify(simulate(parse_program(overlapping)[0]), []).failed
    assert sorted(r.type for r in failed) == ["modules_disjoint", "openings_on_wall", "rooms_inside"]
    assert all(r.sids for r in failed)                 # every violation points at statements


# --------------------------------------------------------------------------- repair primitives
def test_gate_modes():
    good, worse = evaluate(GOLD, CONS), evaluate(bad("length: 4000", "length: 4500"), CONS)
    assert gate(worse, good, "strict").accept
    assert not gate(good, worse, "strict").accept and not gate(good, worse, "total").accept
    assert gate(good, worse, "none").accept


def test_apply_patch_respects_read_only():
    c = evaluate(GOLD, CONS)
    lines, refused = apply_patch(c, "L1: DELETE\nL7: DELETE\nL7+: // nothing", editable={7})
    assert refused == ["L1: read-only"] and len(lines) == 7 and lines[-1] == "// nothing"


def test_search_repairs_single_errors():
    for old, new in [('alignment: "east"', 'alignment: "west"'), ("dimension: 1700", "dimension: 2500"),
                     ('direction: "west", dimension', 'direction: "east", dimension'),
                     ("length: 4000, width: 2500", "length: 2500, width: 4000")]:
        fixed, _ = search(evaluate(bad(old, new), CONS), CONS, BRIEF)
        assert fixed.solved, (old, new, fixed.report.feedback())


# --------------------------------------------------------------------------- agents with a fake LLM
class FakeLLM:
    """Answers each agent from a script keyed by role, and records what it was asked."""
    name = "fake"

    def __init__(self, **answers):
        self.answers = {k: list(v) if isinstance(v, list) else [v] for k, v in answers.items()}
        self.prompts = []

    def __call__(self, system, user):
        role = ("planner" if "checkable requirements" in system else
                "repairer" if "You repair" in system else "coder")
        self.prompts.append((role, user))
        queue = self.answers[role]
        return Reply(queue.pop(0) if len(queue) > 1 else queue[0], self.name, 100, 50, 0.01)


def test_planner_parses_and_drops_invalid():
    payload = [{"type": "module_size", "args": {"module": "Module 1", "length": 5000, "width": 3000}},
               {"type": "module_size", "args": {"module": "Module 1"}},            # missing args
               {"type": "door", "args": {"host": "Bathroom", "side": "east"}, "assumed": True}]
    ledger = Ledger()
    cons = Planner(FakeLLM(planner=f"```json\n{json.dumps(payload)}\n```"), ledger)(BRIEF)
    assert [c.type for c in cons] == ["module_size", "door"] and cons[1].hard is False
    assert ledger.n == 1


def test_ours_repairs_with_patch_and_rejects_regressions():
    broken = bad('alignment: "east"', 'alignment: "west"')
    regressing_patch = "```\nL1: Module module_1 = new Module(name: \"Module 1\", point: initial_point, length: 9000, width: 3000);\n```"
    fixing_patch = ("```\nL2: Module module_2 = new Module(name: \"Module 2\", module: module_1, direction: \"north\", "
                    "length: 4000, width: 2500, alignment: \"east\", offset_direction: \"none\", offset: 0);\n```")
    llm = FakeLLM(coder=f"```csharp\n{broken}\n```", repairer=[regressing_patch, fixing_patch],
                  planner="```json\n[]\n```")
    ledger = Ledger()
    team = Team(coder=Coder(llm, ledger), planner=lambda brief: CONS, repairer=Repairer(llm, ledger))
    ours = solve(BRIEF, team, PRESETS["ours-no_search"])
    assert ours.final.solved
    assert [t["accepted"] for t in ours.trace if t["step"] == "patch"] == [False, True]
    assert "read-only" in llm.prompts[1][1]          # the repairer saw a scoped, partly read-only program


def test_unrestricted_keeps_a_regressing_patch():
    broken = bad('alignment: "east"', 'alignment: "west"')
    regressing_patch = "L1: Module module_1 = new Module(name: \"Module 1\", point: initial_point, length: 9000, width: 3000);"
    llm = FakeLLM(coder=broken, repairer=regressing_patch)
    team = Team(coder=Coder(llm, Ledger()), planner=lambda brief: CONS, repairer=Repairer(llm, Ledger()))
    out = solve(BRIEF, team, PRESETS["unrestricted"])
    assert out.trace[1]["accepted"] and not out.final.solved
    assert len(out.final.failing) > len(evaluate(broken, CONS).failing)


# --------------------------------------------------------------------------- incomplete briefs (d2)
def test_relaxed_constraints_hold_on_gold_and_catch_missing_things():
    from framework.constraints import apply_omissions
    omitted = [c.to_dict() for c in CONS if c.type in ("room_strip", "door")]
    relaxed = apply_omissions(CONS, omitted)
    types = sorted(c.type for c in relaxed)
    assert "room_strip" not in types and "door" not in types
    assert {"room_in", "door_on"} <= set(types)
    assert evaluate(GOLD, relaxed).solved
    # A bathroom of another size elsewhere in Module 2 satisfies the relaxed brief, not the full one.
    moved = bad("dimension: 1700", "dimension: 1200")
    assert evaluate(moved, relaxed).solved and not evaluate(moved, CONS).solved
    # ...but dropping the door, or putting the bathroom in the wrong module, still fails.
    no_door = "\n".join(GOLD.splitlines()[:-1])
    assert not evaluate(no_door, relaxed).solved
    assert not evaluate(bad("module: module_2, unit: unit, direction", "module: module_1, unit: unit, direction"), relaxed).solved


def test_eval_judges_d2_omission_aware():
    from framework.agents import OracleCoder
    from framework.eval import judge
    from framework.orchestrator import PRESETS, Team, solve
    omitted = [c.to_dict() for c in CONS if c.type == "room_strip"]
    record = {"id": "x_d2", "description": BRIEF, "code": GOLD, "extras": {"omitted": omitted}}
    moved = bad("dimension: 1700", "dimension: 1200")
    out = solve(BRIEF, Team(coder=lambda brief, cons: moved), PRESETS["one_shot"])
    row = judge(record, out)
    assert row["variant"] == "d2" and row["success"] and not row["success_full"]


def test_load_reports_available_splits(tmp_path):
    import pytest
    from framework.eval import load
    (tmp_path / "unseen.json").write_text("[]")
    assert load("unseen", tmp_path) == []
    with pytest.raises(SystemExit, match="unseen"):
        load("test", tmp_path)
