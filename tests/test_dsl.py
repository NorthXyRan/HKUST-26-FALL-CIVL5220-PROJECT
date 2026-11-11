import pytest

from framework.dsl import DependencyGraph, ParseError, Ref, parse_program, print_program

EXAMPLE = """
Module module_1 = new Module(name: "Module 1", point: initial_point, length: 5655, width: 2710);
Module module_2 = new Module(name: "Module 2", module: module_1, direction: "north", length: 4855, width: 2450, alignment: "east", offset_direction: "none", offset: 0);
Module module_4 = new Module(name: "Module 4", module: module_1, direction: "south", length: 1800, width: 3450, alignment: "west", offset_direction: "none", offset: 0);
List<Module> new_modules = Utils.SplitModule(module: module_4, direction: "west-east", ratio: 0.5);
Module module_4_north = new_modules[0];
Unit unit = new Unit(name: "Unit", modules: new List<Module> { module_1, module_2, module_4_north });
Room living_room = new Room(name: "Living Room", module: module_1, unit: unit, regular: true);
Room bathroom = new Room(name: "Bathroom", module: module_2, unit: unit, direction: "west", dimension: 1700, open: false);
Utils.CreateDoorForRoom(room: bathroom, direction: "east", alignment: "south", offset: 0, set: "none", set_dimension: 0);
Utils.CreateHole(module: module_1, direction: "north", alignment: "east", offset: 2305, dimension: 850);
"""


def test_parse_resolves_overloads():
    prog, issues = parse_program(EXAMPLE)
    assert issues == []
    sigs = [s.sig for s in prog.stmts]
    assert sigs == ["Module.absolute", "Module.relative", "Module.relative", "Utils.SplitModule", None,
                    "Unit.modules", "Room.module", "Room.module_direction", "Utils.CreateDoorForRoom",
                    "Utils.CreateHole"]
    assert prog.stmts[1].args["module"] == Ref("module_1")


def test_positional_equals_named():
    named, _ = parse_program(EXAMPLE)
    positional, issues = parse_program(print_program(named, style="positional"))
    assert issues == []
    assert [(s.sig, s.args) for s in named.stmts] == [(s.sig, s.args) for s in positional.stmts]


def test_defaults_are_filled():
    prog, _ = parse_program('Module m = new Module("M", initial_point, 1000, 2000);\n'
                            'Module n = new Module(name: "N", module: m, direction: "east", length: 1, width: 2);')
    assert prog.stmts[1].args["alignment"] == "none" and prog.stmts[1].args["offset"] == 0
    assert prog.stmts[1].explicit == ("name", "module", "direction", "length", "width")


@pytest.mark.parametrize("line, kind", [
    ('Module m = new Modul(name: "M", point: initial_point, length: 1, width: 1);', "unknown_function"),
    ('Utils.CreateWindow(module: m, direction: "north");', "unknown_function"),
    ('Room r = new Room(name: "R", unit: nowhere, regular: true);', "undefined_variable"),
    ('Module m = new Module(name: "M", point: initial_point, length: 1);', "bad_arguments"),
    ('Module m = new Module(name: "M", module: x, direction: "up", length: 1, width: 1);', "undefined_variable"),
    ('Module m = new Module(name: "M", point: initial_point, length: 1, width: 1', "syntax"),
])
def test_errors_are_classified(line, kind):
    _, issues = parse_program(line)
    assert len(issues) == 1 and issues[0].kind == kind, issues


def test_enum_values_are_checked():
    code = ('Module m = new Module("M", initial_point, 1000, 2000);\n'
            'Module n = new Module(name: "N", module: m, direction: "up", length: 1, width: 2);')
    _, issues = parse_program(code)
    assert issues[0].kind == "bad_arguments" and "'up'" in issues[0].message


def test_bad_statement_does_not_stop_parsing():
    code = 'Module m = new Module("M", initial_point, 1000, 2000);\nbroken line;\nUnit u = new Unit("U", new List<Module> { m });'
    prog, issues = parse_program(code)
    assert len(prog.stmts) == 2 and issues[0].line == 2


def test_strict_raises():
    with pytest.raises(ParseError):
        parse_program("garbage;", strict=True)


def test_dependency_graph():
    prog, _ = parse_program(EXAMPLE)
    g = DependencyGraph(prog)
    sid = {s.var or s.sig: s.sid for s in prog.stmts}
    # Everything placed relative to module_1 depends on it.
    assert {sid["module_2"], sid["module_4"], sid["bathroom"], sid["Utils.CreateDoorForRoom"]} <= g.descendants(sid["module_1"])
    assert g.ancestors(sid["Utils.CreateDoorForRoom"]) >= {sid["bathroom"], sid["module_2"], sid["module_1"]}
    # bathroom -> unit -> module_4_north -> split(module_4), so module_4 *is* an ancestor;
    # but siblings are independent.
    assert sid["module_4"] in g.ancestors(sid["bathroom"])
    assert sid["module_4"] not in g.ancestors(sid["module_2"])
    assert sid["Utils.CreateHole"] not in g.ancestors(sid["Utils.CreateDoorForRoom"])
