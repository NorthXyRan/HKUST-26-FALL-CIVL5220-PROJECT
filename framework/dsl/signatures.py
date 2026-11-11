"""Signature table for the Text2MBL action language (the C# library in revit/text2mbl_csharp).

Every callable is described once here; the parser, printer, simulator and (later) the
Revit-side interpreter all key off the overload ``id``.  The ``document`` argument of the
C# library is implicit and never appears in programs.

Parameter types
---------------
``str``      free string (names)
``dir``      one of north/south/east/west
``align``    dir or "none"
``corner``   northeast/northwest/southeast/southwest
``split``    north-south / west-east
``set``      none/in/out (the C# library only distinguishes none vs. not-none)
``num``      number (mm, or a ratio for SplitModule)
``bool``     true/false
``Module`` / ``Unit`` / ``Room``           references to earlier variables
``List<Module>`` / ``List<double>``       list literals
``UV``       ``initial_point`` or ``new UV(x, y)`` (mm)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

DIRECTIONS = ("north", "south", "east", "west")
CORNERS = ("northeast", "northwest", "southeast", "southwest")
SPLITS = ("north-south", "west-east")
SETS = ("none", "in", "out")

REQUIRED = object()


@dataclass(frozen=True)
class Param:
    name: str
    type: str
    default: Any = REQUIRED

    @property
    def required(self) -> bool:
        return self.default is REQUIRED


@dataclass(frozen=True)
class Signature:
    id: str            # overload id, e.g. "Room.unit_corner"
    callee: str        # "Module" | "Unit" | "Room" | "Utils.<Method>"
    params: tuple[Param, ...]
    returns: str | None  # type of the value produced, None for void
    doc: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def kind(self) -> str:
        return "constructor" if not self.callee.startswith("Utils.") else "function"

    def param(self, name: str) -> Param | None:
        return next((p for p in self.params if p.name == name), None)


def P(name: str, type_: str, default: Any = REQUIRED) -> Param:
    return Param(name, type_, default)


_MOVE = (P("alignment", "align", "none"), P("offset_direction", "align", "none"), P("offset", "num", 0))
_CORNER = (P("corner", "corner"), P("length", "num"), P("width", "num"),
           P("offset_direction", "align", "none"), P("offset", "num", 0), P("open", "bool", False))
_DOOR_SET = (P("set", "set", "none"), P("set_dimension", "num", 0))

SIGNATURES: tuple[Signature, ...] = (
    # ---- Module -------------------------------------------------------------
    Signature("Module.absolute", "Module",
              (P("name", "str"), P("point", "UV"), P("length", "num"), P("width", "num")), "Module",
              "Module whose south-west corner is at `point` (mm)."),
    Signature("Module.relative", "Module",
              (P("name", "str"), P("module", "Module"), P("direction", "dir"), P("length", "num"),
               P("width", "num"), *_MOVE), "Module",
              "Module placed on the `direction` side of `module`, aligned and offset."),
    # ---- Unit ---------------------------------------------------------------
    Signature("Unit.modules", "Unit", (P("name", "str"), P("modules", "List<Module>")), "Unit",
              "Unit made of whole modules."),
    Signature("Unit.direction", "Unit",
              (P("name", "str"), P("modules", "List<Module>"), P("direction", "dir"),
               P("dimensions", "List<double>")), "Unit",
              "Unit made of a strip of depth dimensions[i] on the `direction` side of each module."),
    # ---- Room ---------------------------------------------------------------
    Signature("Room.module", "Room",
              (P("name", "str"), P("module", "Module"), P("unit", "Unit"), P("regular", "bool", True)), "Room",
              "Whole module (regular) or the remainder of the module (regular=false)."),
    Signature("Room.unit", "Room",
              (P("name", "str"), P("unit", "Unit"), P("regular", "bool", True)), "Room",
              "Whole unit (regular) or the remainder of the unit (regular=false)."),
    Signature("Room.central", "Room",
              (P("name", "str"), P("unit", "Unit"), P("central_point", "UV"), P("length", "num"),
               P("width", "num")), "Room", "Rectangle centred on `central_point` (mm)."),
    Signature("Room.unit_direction", "Room",
              (P("name", "str"), P("unit", "Unit"), P("direction", "dir"), P("dimension", "num"),
               P("open", "bool", False)), "Room", "Strip of depth `dimension` on one side of the unit."),
    Signature("Room.module_direction", "Room",
              (P("name", "str"), P("module", "Module"), P("unit", "Unit"), P("direction", "dir"),
               P("dimension", "num"), P("open", "bool", False)), "Room",
              "Strip of depth `dimension` on one side of the module."),
    Signature("Room.unit_corner", "Room", (P("name", "str"), P("unit", "Unit"), *_CORNER), "Room",
              "length x width rectangle in a corner of the unit."),
    Signature("Room.module_corner", "Room",
              (P("name", "str"), P("module", "Module"), P("unit", "Unit"), *_CORNER), "Room",
              "length x width rectangle in a corner of the module."),
    Signature("Room.relative", "Room",
              (P("name", "str"), P("unit", "Unit"), P("room", "Room"), P("direction", "dir"),
               P("length", "num"), P("width", "num"), *_MOVE, P("open", "bool", False)), "Room",
              "Room placed on the `direction` side of another room."),
    # ---- Utils --------------------------------------------------------------
    Signature("Utils.CreateDoorForModule", "Utils.CreateDoorForModule",
              (P("module", "Module"), P("direction", "dir"), P("alignment", "align"), P("offset", "num", 0),
               *_DOOR_SET), None, "Door on a module wall, `offset` from the `alignment` end."),
    Signature("Utils.CreateDoorOnMidpointForModule", "Utils.CreateDoorOnMidpointForModule",
              (P("module", "Module"), P("direction", "dir"), *_DOOR_SET), None, "Door at the middle of a module wall."),
    Signature("Utils.CreateDoorForRoom", "Utils.CreateDoorForRoom",
              (P("room", "Room"), P("direction", "dir"), P("alignment", "align"), P("offset", "num", 0),
               *_DOOR_SET), None, "Door on a room wall, `offset` from the `alignment` end."),
    Signature("Utils.CreateDoorOnMidpointForRoom", "Utils.CreateDoorOnMidpointForRoom",
              (P("room", "Room"), P("direction", "dir"), *_DOOR_SET), None, "Door at the middle of a room wall."),
    Signature("Utils.CreateHole", "Utils.CreateHole",
              (P("module", "Module"), P("direction", "dir"), P("alignment", "align"), P("offset", "num"),
               P("dimension", "num")), None, "Passage: gap of width `dimension` in a module wall."),
    Signature("Utils.MergeModules", "Utils.MergeModules", (P("modules", "List<Module>"),), None,
              "Remove the walls between the listed modules."),
    Signature("Utils.SplitModule", "Utils.SplitModule",
              (P("module", "Module"), P("direction", "split"), P("ratio", "num")), "List<Module>",
              "Split a module; returns [west, east] (north-south) or [north, south] (west-east)."),
)

BY_ID: dict[str, Signature] = {s.id: s for s in SIGNATURES}
BY_CALLEE: dict[str, list[Signature]] = {}
for _s in SIGNATURES:
    BY_CALLEE.setdefault(_s.callee, []).append(_s)

# Door geometry constants from the C# library (mm).
DOOR_WIDTH = 810.0                      # "Doors_IntSgl" family
MODULE_DOOR_EDGE = 580.0                # CreateDoorForModule: centre = corner + offset + 580
ROOM_DOOR_EDGE = 500.0 + 0.25 * 304.8   # CreateDoorForRoom: centre = corner + offset + 500 mm + 0.25 ft
