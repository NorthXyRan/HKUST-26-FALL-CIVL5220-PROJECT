# Dataset spec (all data must follow this)

Every dataset in the project (Text2MBL gold, and our own records from `pipeline/pdf2json.py`) uses **one format**,
so that the framework, evaluation and checker work on any of them unchanged.

## 1. Record format

One JSON file per split, holding a list of records:

```json
{
  "id": "mic_steel_MIC0142025_p001_l01_d1",
  "description": "Module 1 is 2500 mm long and 6100 mm wide. Module 2 ... (natural-language brief)",
  "code": "Module module_1 = new Module(name: \"Module 1\", point: initial_point, length: 2500, width: 6100);\n...",
  "coordinate": "MODULE:\n[Module 1|x coordinate=0.0|y coordinate=0.0|length=2500.0|width=6100.0]\nUNIT:\n...\nROOM:\n...",
  "source": {"pdf": "steel_MIC0142025_GL/steel_MIC0142025_GL__p001__panel02.pdf", "layout": 1},
  "extras": {"windows": [...], "notes": [...]}
}
```

| Field | Rule |
|---|---|
| `id` | Unique. `mic_<material>_<MIC number>_p<page>_l<layout>_d<description variant>`. |
| `description` | A brief **written from the layout**, in the style of Text2MBL: dimensions in mm, relations such as "north of Module 1, aligned east", rooms, doors. Not the vision model's summary of the drawing. |
| `code` | **Text2MBL API only** (see `framework/dsl/signatures.py` or `framework/agents/prompts/text2mbl_coder.txt`), with named arguments and one statement per line. No `CreateRoomAtCoordinates`, `CreateWindowAtCoordinates`, `SetWallHeight` or `TranslatePointMm`; those functions do not exist. |
| `coordinate` | Generate it, never hand-write it: `framework.sim.to_coordinate_string(framework.sim.simulate(program))`. |
| `source`, `extras` | Optional. Put anything the API cannot express here (windows, door widths other than 810, wall heights). |

## 2. Converting `pdf2json` Layout JSON → Text2MBL code

Only `make_record` in `pipeline/pdf2json.py` needs replacing; the extraction (`Layout` schema) stays.

| Layout element | Text2MBL statement |
|---|---|
| First module | Translate all coordinates so it sits at the origin, then `new Module(name, point: initial_point, length, width)`. |
| Every other module | Find an already-placed module it touches, then `new Module(name, module: <that module>, direction, length, width, alignment, offset_direction, offset)`. For north/south placements, `alignment` is `"west"` if the west edges line up and `"east"` if the east edges do; otherwise use `"west"` plus `offset` / `offset_direction` (east/west). East/west placements work the same way with south/north. A module that touches nothing: `point: new UV(x, y)` (mm), and add a note. |
| Unit | `new Unit(name, modules: new List<Module> { ... })`. |
| Room = whole module | `new Room(name, module, unit, regular: true)`. |
| Room = the "rest" of a module | `new Room(name, module, unit, regular: false)`. |
| Room = full-width strip on one side | `new Room(name, module, unit, direction, dimension, open: false)`. |
| Room in a corner | `new Room(name, module, unit, corner, length, width, offset_direction: "none", offset: 0, open: false)`. |
| Room spanning modules (`module_id = null`) | The same, using the `unit` overloads. Fallback: `new Room(name, unit, central_point: new UV(cx, cy), length, width)`. |
| Door hosted on a room | `Utils.CreateDoorForRoom(room, direction: <wall>, alignment: "west"/"south", offset: c − 576.2, ...)`, where `c` = door centre measured from the west/south end = `offset_mm + width_mm/2`. If the result is negative, measure from the other end with `alignment: "east"/"north"`, or use `CreateDoorOnMidpointForRoom` when the door is centred. |
| Door hosted on a module | `Utils.CreateDoorForModule(...)`, same rule with `c − 580`. |
| Passage in a module wall | `Utils.CreateHole(module, direction: <wall>, alignment: "west"/"south", offset: offset_mm, dimension: width_mm)`. |
| Passage in a room wall | Only if that wall lies on a module wall; convert to the module's coordinates. Otherwise put it in `extras`. |
| Window, wall height, slab | Not supported by the API, so put them in `extras`. |

The constants 576.2 / 580 / 810 come from the C# library (`framework/dsl/signatures.py`), which the simulator uses
too, so the converted door lands where the drawing shows it.

## 3. Descriptions

For each layout, write **two** descriptions, as Text2MBL does:
- `d1`: detailed. Every module size and relation, every room, every door.
- `d2`: partially specified. Leave some details out on purpose, and list what was left out under
  `extras.omitted` (used for the "incomplete brief" test).

Generate them with an LLM *from the converted code*, then check them by hand against the drawing.

## 4. Splits and leakage

- Split **by source design** (MIC number), never by record: both descriptions and all layouts of one MIC go to the same split.
- Text2MBL already covers the BD list up to about early 2025, so **only 2025–2026 MIC numbers** are guaranteed unseen.
  Those 7 PDFs form our `unseen` test split.

## 5. Acceptance check

Before pushing a dataset file:

```bash
python3 scripts/check_dataset.py datasets/mic/extracted/<split>.json
```

It must report **0 errors**. Warnings (overlaps, rooms sticking out, doors off a wall) need a look. Fix them if they
come from conversion; keep them if the drawing really says so, and add a note.
