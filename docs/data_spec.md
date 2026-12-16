# Dataset spec (all data must follow this)

This spec covers text-to-program records. The independent PDF reprojection
references use a separate [evaluation schema](reprojection_evaluation.md) with
source geometry, calibrated views and review provenance; they are not gold-code
training records and are not checked by `scripts/check_dataset.py`.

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

The extraction (`Layout` schema, prompt and `check_layout`) is unchanged. `make_record` now delegates to
`pipeline/text2mbl.py`; the full pipeline emits both description variants, provenance and conversion checks.

| Layout element | Text2MBL statement |
|---|---|
| First module | Translate all coordinates so it sits at the origin, then `new Module(name, point: initial_point, length, width)`. |
| Every other module | Find an already-placed module it touches, then `new Module(name, module: <that module>, direction, length, width, alignment, offset_direction, offset)`. For north/south placements, `alignment` is `"west"` if the west edges line up and `"east"` if the east edges do; otherwise use `"west"` plus `offset` / `offset_direction` (east/west). East/west placements work the same way with south/north. A module that touches nothing: `point: new UV(x, y)` (mm), and add a note. |
| Unit | `new Unit(name, modules: new List<Module> { ... })`. |
| Unit excludes a balcony strip | `new Unit(name, modules, direction: "south", dimensions: new List<double> { occupied_depth_1, ... })`. Physical modules keep their printed dimensions. |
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

The current converter generates controlled English **from the converted program**. This keeps numerical facts
and names reproducible. `d2` retains the module specifications and room/opening identities but omits detailed
room placement and opening measurements. `extras.omitted` stores the corresponding gold constraint objects;
the same code and coordinates are shared by both variants. For a module-only layout, `d2` omits the first
module's dimensions instead. LLM paraphrases can be added later, after checking that their facts are unchanged.

Check both briefs against the drawing. This project's deliberately incomplete `d2` is an extension: Text2MBL's
original two descriptions use different expressions and narrative orders, rather than this omission protocol.
An incomplete-brief evaluation must distinguish omitted gold constraints from explicitly stated requirements.
`framework.eval` does this automatically: omitted constraints are replaced by relaxed ones (`room_in`, `door_on`,
`hole_on`; see `framework/constraints/relax.py`), and `success_full` still reports the full-gold score.

## 4. Splits and leakage

- Split **by source design** (MIC number), never by record: both descriptions and all layouts of one MIC go to the same split.
- The seven 2025–2026 PDFs are **candidates** for the `unseen` test split. A later approval year alone does not
  prove the design is absent from Text2MBL. Until the authors' MIC mapping/overlap check is available,
  `source.overlap_with_text2mbl` remains `not_yet_verified`.
- This dataset is reserved for evaluation. Do not also use these MIC groups for training.

## 5. Acceptance check

Before pushing a dataset file:

```bash
python3 scripts/check_dataset.py datasets/mic/extracted/<split>.json
```

It must report **0 errors**. Warnings (overlaps, rooms sticking out, doors off a wall) need a look. Fix them if they
come from conversion; keep them if the drawing really says so, and add a note.

## 6. Running the updated generator

Run from the repository root, using Python 3.11+ with Pillow and Pydantic 2.7+. Rendering uses PDFium when
installed, or Poppler (`pdfinfo`, `pdftoppm`, `pdftotext`). Put `OPENAI_API_KEY` and `OPENAI_MODEL` in the ignored
root `.env`, or export them. Use a model that supports images and the existing structured-output request.

```bash
# Preview the seven original sheets without API calls.
python pipeline/pdf2json.py --dry-run --output _local/data_preview_2025_2026
# Start with one source, inspect it, then process the seven source PDFs.
python pipeline/pdf2json.py --mic concrete_MIC0182025 --limit 1
python pipeline/pdf2json.py --years 2025 2026
python scripts/check_dataset.py datasets/mic/extracted/unseen.json
# Rebuild edited extraction/audit files offline, without another vision call.
python pipeline/pdf2json.py --from-extraction saved_audits/ --output datasets/mic/extracted
```

The default input is `raw_pdfs/` so dimensions and adjacent views retain their original context. `--input
datasets/mic/panels` also works after `pipeline/split_mic.py` has rebuilt the panels; choose original sheets or panels, since mixing them duplicates designs.
`unseen.json` and `dataset.json` contain only the current invocation's records. Always run the complete selected
source set for the final aggregate; a one-source trial replaces the aggregate with that trial's records.
`--code-only` is a legacy diagnostic option and deliberately does not emit a complete dataset record.

Each source audit stores the extracted geometry, errors and conversion status. Bad/unrepresentable layouts
remain in the audit with `needs_review` and are excluded from the dataset; processing other layouts continues.
The command returns nonzero when a source failed, layouts remain unresolved or no records were generated.

The converter compares source rectangles, door centres and supported passage intervals with simulated output
at 1e-6 mm tolerance. It does **not** snap a small geometric gap closed. Module/room names are made unambiguous;
the original names and geometry remain in `extras.source_geometry`. Door widths are standardized to the API's
810 mm while preserving their centres, with the original widths recorded. If the standardized door would not
fit, conversion rejects that layout instead of moving the door. Unsupported internal passages and windows
remain in extras, with their exclusions recorded. Unsupported 3D defaults are absent from the program/brief.

The schema does not explicitly label wall openness or remainder rooms. Closed partitions are recorded as an
assumption unless an open kitchen is explicitly evidenced. Reviewed annotations can override this in a saved
audit layout, for example `"annotations": {"rooms": {"living_room_id": {"remainder": true},
"kitchen_id": {"open": true}}}`. Remainders require the host's bounding envelope and are created last.
For a dwelling occupying only part of each physical module, add `"unit": {"direction": "south",
"dimensions": {"module_id": 8600, "other_module_id": 6195}}` inside `annotations`. Every source module must
have one valid depth. Ordinary rooms must fit within these dwelling strips; the converter independently
checks that the simulated strip regions reproduce the annotations.

`extras.validation` separates representable geometry checks from width normalization/unsupported features.
Drawing review remains `pending` and `revit_validated` remains false: passing the simulator and dataset checker
does not establish that the extraction matches the drawing or that actual Revit execution succeeds.

## 7. Reviewed manual curation (no extra API key)

The latest user instruction on 2026-11-18 **authorizes estimates** to complete the new data. This supersedes
the earlier no-estimation choice. The initial strict transcriptions remain in `datasets/mic/manual_extractions/`;
completed annotations are in `datasets/mic/estimated_extractions/`. Both sets refer to the same seven source
PDFs / 28 pages and preserve source hashes and page/view numbers. An extra API key is unnecessary for this route.

```bash
python scripts/curate_mic.py --source-dir datasets/mic/estimated_extractions --allow-estimates
python scripts/review_mic.py
python scripts/check_dataset.py datasets/mic/extracted/unseen.json
```

Current delivery: **45 drawn residential views, 90 d1/d2 records; 39 distinct programs within MIC groups,
78 records after deduplication**. There are six residential MIC groups; the seventh source is office-only
and excluded. `unseen.json` is the recommended evaluation aggregate; `unseen_by_mic/` partitions exactly the
same records by MIC. `all_views.json` retains duplicates for tracing the original drawings.

`source_review_report.json` records page/view decisions and exclusions. `validation_report.json` reports
0 errors / 0 warnings for the aggregate and six MIC files, plus preservation checks for 7 PDF fingerprints,
45 original transcriptions, 278 known module coordinate/dimension values, 7 dimensioned bathroom rectangles
and 2 dimensioned entry openings. `layout_review.html` provides simulator previews, source links, both
briefs and code. `geometry_reviewed.json` is a compatibility copy of `all_views.json`.

Every final record is labelled `extras.contains_estimates=true`, `extras.completeness="complete"` and
`source.annotation_quality="schematic_estimated"`. Complete means complete for the declared room-level
schematic target. It does not imply exact measured reconstruction. Per-object `basis` and `evidence` are in
`extras.source_geometry`, with a convenient `extras.estimated_objects` list. `extras.original_transcription`
retains the initial incomplete geometry; `extras.estimation` states the method and semantic assumptions.
`extras.duplicate_geometry_of` identifies repeated programs in `all_views.json`.

Estimation and abstraction rules:

- Keep printed dimensions and explicit dimension-chain calculations. Estimate unmeasured room extents and
  opening centres from plan proportions calibrated to the dimensioned module, generally rounded to about
  50 mm. The estimates have **no measured error bound**.
- Four `steel_MIC0012025` views have overall depths that include attached corridor slabs. Estimate their
  occupied rectangular bodies separately; preserve the original gross dimension evidence.
- `concrete_MIC0192025` balcony regions are excluded through annotated dwelling strips, while the physical
  module envelopes retain their printed dimensions and joints.
- Room targets are nominal functional/reference rectangles. Open kitchens may include wall strips to use a
  supported Text2MBL side/corner constructor; initial clear-span evidence remains available. Living/dining
  uses explicit remainder semantics, after bathroom/kitchen rooms have been created.
- Bathroom targets follow the enclosed bathroom/cubicle, or the dimensioned bathroom envelope where that
  was already established. Fixtures and smaller internal toilet/bath partitions are not separate target rooms.
  Source spaces without functional labels keep neutral names rather than invented bedroom functions.
- Doors use the reviewed centre; Text2MBL standardizes the width to 810 mm. Original widths and normalization
  records remain in extras. Visible module-interface passages use reviewed intervals. Rotated views use the
  correspondingly rotated interval; continuous interface walls stay closed. Site-assembly connectivity is
  not inferred merely to force a connected model.
- Windows, facade details, fixtures and public corridors are outside this room-level target. Office-only
  `steel_MIC022026` and the management/fire/security views in `steel_MIC032026` are explicitly excluded.

The curator checks source hashes, source rectangles, door centres, passage intervals and geometric
well-formedness before accepting an annotation. The review command additionally checks preservation of the
initial evidence, d1/d2 rebuilding, deduplication and the MIC partition. `drawing_review` is
`approved_schematic_with_estimates`; `revit_validated` stays false. Actual Revit execution and source-design
overlap verification remain separate work. The final records are usable for experiments with this stated
annotation quality; they are not labelled exact as-built ground truth.

To reproduce the earlier strict alternative separately:

```bash
python scripts/curate_mic.py --output _local/mic_strict_review
```

This yields 82 partial records / 0 complete records. The checker rejects partial and empty datasets for
acceptance. Unknown source objects stay in the audit and partial record metadata. Always rebuild all seven
completed audit files together for the final aggregate; each run replaces the generated splits, including
empty ones, so stale accepted records cannot survive a rejected rebuild.
