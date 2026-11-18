# MiC reprojection pilot — draft reference data

Three designs, six views from **two** source PDFs. This is a small development
pilot, not an independent test set. Type A and B from the same source must stay
together in any future train/dev/test split.

**All annotations are assistant drafts pending independent human review.** No
human sign-off, Revit execution, or PDF-to-3D agent accuracy is claimed. Original
PDF SHA256s are recorded and checked before evaluation. Original data is unchanged.

| Design | Plan | Second view | Scored features |
|---|---|---|---|
| concrete_MIC0182025 Type A | 2985 × 6000 mm | Elevation A, dimensioned height 3140 mm | Rectangular module envelope; two outer window-group contours in elevation |
| concrete_MIC0182025 Type B | 3000 × 6000 mm | Elevation A, dimensioned height 3140 mm | Same scope |
| steel_MIC0142025 Type A | 2800 × 4600 mm | Section 2, looking toward the rear windows | Plan envelope; two background window-group contours in section |

The concrete elevation's horizontal direction is **opposite** the plan's X axis;
the architectural fin and bathroom positions establish this correspondence.
Its elevation Z origin is the bottom of the dimensioned module, not an invented
finished-floor level. Steel uses SFL as Z=0. Its 2648 mm SFL-to-head dimension is
not an overall solid height. Its section includes windows behind the cutting
plane: this pilot evaluates those windows using orthographic projection, **not**
mesh/plane intersection. The core supports true intersections separately.

## Contents

- `annotations.json`: view grouping, source locations, fixed frames/calibration,
  traced reference polylines, scope/valid regions, dimensional cross-checks.
- `images/*.png`: crops of the original PDFs at 2 pixels/PDF point (144 DPI).
- `images/*__reference.png`: independently reviewable source overlays, green
  envelopes and magenta window contours. No synthetic prediction is drawn here.
- `reference_contact_sheet.png`: compact visual index of all six reference overlays.
- `controls/*.json`: triangulated **synthetic controls**, built from printed
  dimensions. Window groups are thin proxy boxes; these are not physical solid
  windows, real BIM models, or agent outputs.

Coordinates were visually traced from the original PDF render, independently of
the controls. Uniform scale comes from the printed horizontal overall dimension;
vertical dimensions check the result independently. The largest observed vertical
cross-check residual is about 12.6 mm. We do not stretch X and Y separately or fit
the scale/pose to each candidate.

The concrete sheet says **DO NOT SCALE THIS DRAWING**. Traced references therefore
measure schematic line agreement, not authoritative construction dimensions.
Printed dimensions take precedence. Horizontal placement of the steel windows
is also schematic; review it before promoting the reference to a benchmark.

## Evaluation scope and limitations

This first version evaluates module envelopes and window-group outer contours.
It does not evaluate walls, doors, mullions, internal room boundaries, fixtures,
materials, hidden geometry, wall thickness, or BIM element editability. A solid
box can pass the envelope layer: scores must never be called full 3D accuracy.

The valid polygons are explicit, fixed evaluation support with margins for
displaced geometry; out-of-support length is reported. Ignore polygons are empty
in the initial curated vector layers: text/dimension annotations never enter the
reference polylines. Other semantic categories are explicitly out of scope.
The evaluated valid area can extend beyond the displayed source crop; JSON holds
the full support. Future uncertain geometry should be masked explicitly.

Tolerance is **25 mm**, sampling step at most **10 mm**. These are pilot settings
for traced linework, not engineering acceptance standards. Record and freeze
reviewed settings before comparing agents. At this tolerance the nominal controls
score 100% even though their geometric distances are not exactly zero.

## Reproduce

From the repository root, using a Python environment with the pipeline's Pillow
and pypdfium2 dependencies:

```bash
python scripts/prepare_reprojection_pilot.py
python scripts/evaluate_reprojection.py --out runs/reprojection_pilot
python -m pytest tests/test_reprojection.py -q
```

The preparer intentionally regenerates this draft dataset and the synthetic
controls. Make annotation corrections in its curated recipe, regenerate, and
review the changes together. Keep independent human review provenance when
releasing a frozen benchmark.

The report is standalone HTML with a model/control selector and switches for
source image, reference lines, and predictions. `summary.json` holds all metrics,
per-view predictions, missing-input coverage and outside-scope diagnostics.
See [the schema and workflow](../../../docs/reprojection_evaluation.md) for
submitting actual model outputs.
