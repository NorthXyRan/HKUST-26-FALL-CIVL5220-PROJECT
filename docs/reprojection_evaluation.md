# PDF ↔ 3D projection evaluation, pilot v0.1

This adds an evaluation path alongside Text2MBL's text-to-program benchmark.
It compares fixed 3D projections with independently traced PDF references.
It does not modify `framework.eval` or depend on its gold code/coordinate fields.

## Implemented

1. A curated draft data package: three designs / six views / two source PDFs.
2. Reproducible source cropping, view pairing, fixed calibration, and reference
   overlay generation in `scripts/prepare_reprojection_pilot.py`.
3. Standard-library triangle-mesh projection: orthographic silhouettes/open
   boundaries and true plane sections in `framework/reprojection/`.
4. Explicit category/support evaluation with length-weighted line precision,
   recall, F1, symmetric mean distance, and worst-directed P95 distance in mm.
5. Dataset-level scoring and a standalone interactive HTML review report in
   `scripts/evaluate_reprojection.py`.
6. Synthetic controls and behavior tests for missing/extra geometry, scale and
   position errors, height-only errors, masks, and missing cases/views.

The reference package is **assistant_draft**, not human-validated gold. The
evaluation claim is limited to the annotated features. Real agent and Revit
outputs have not been evaluated by this pilot.

Reference image SHA256s and PNG dimensions are validated before scoring. Reports
record annotation, prediction, and evaluator-code SHA256s for reproducibility.

## Data contract

`annotations.json` has `schema_version: 1` and a list of `cases`. A case records
`id`, `source_design_id`, `variant`, `source_pdf`, `source_sha256`, annotation
status/provenance, printed dimensions, and its `views`.

Each view records:

| Field | Meaning |
|---|---|
| `source` | One-based PDF page, panel index, crop in top-left PDF points, source image and review overlay |
| `frame` | `origin_mm`, orthonormal `u`, `v`, `normal` in the case's common 3D coordinates |
| `projection` | `outline` or `section`; section plane is normal · (P − origin) = `plane_offset_mm` |
| `calibration` | Original-source dimension anchors, one uniform scale, independent vertical check, no candidate fitting |
| `annotations` | Category-labelled polylines in view mm, source PDF point coordinates, evidence |
| `evaluation` | Fixed categories, valid/ignore polygons, tolerance and sampling step |
| `notes`, `unscored_content` | Geometric interpretation, uncertainty and coverage limits |

Projection coordinates are `U = dot(P-origin,u)` and `V = dot(P-origin,v)`.
Reference image coordinates are `x = ox + scale*U`, `y = oy - scale*V`.
The submitted model must already use the declared frame and mm. A registered
adapter may perform a known source/BIM coordinate conversion, but must record it;
optimizing scale or pose separately for each evaluated candidate is not supported.

An `outline` ignores depth along the normal, including `plane_offset_mm`. It is
not a camera renderer and does not remove hidden lines caused by occlusion among
objects/concave surfaces. A `section` produces only intersection geometry, not
background windows or annotation symbols. Revit-exported geometry linework can
be supplied directly for richer architectural views.

## Submit a model

```json
{
  "kind": "model_submission",
  "cases": {
    "concrete0182025_A": {
      "units": "mm",
      "objects": [
        {"id": "element-1", "category": "module_envelope",
         "vertices": [[0, 0, 0], [2985, 0, 0], [2985, 6000, 0]],
         "faces": [[0, 1, 2]]}
      ]
    }
  }
}
```

This abbreviated triangle shows the format, not a complete model. Mesh faces are
zero-based, consistently wound triangles; degenerate/non-manifold meshes are
rejected. Object IDs are diagnostic only, not used for matching. Duplicate names
cannot hide missing geometry. Current evaluation categories are
`module_envelope` and `window_opening`. Enclosing envelope geometry and opening
proxies must be derived from the candidate model, never copied from the reference.
Actual structural wall meshes belong in a future independently annotated wall
layer, not mislabeled as an envelope or silently discarded as a model-quality claim.

Alternatively export fixed-frame geometry polylines from Revit:

```json
{
  "kind": "revit_export",
  "cases": {
    "concrete0182025_A": {
      "views": {
        "concrete0182025_A__plan": [
          {"category": "module_envelope", "closed": true,
           "points_mm": [[0, 0], [2985, 0], [2985, 6000], [0, 6000]]}
        ]
      }
    }
  }
}
```

```bash
python scripts/evaluate_reprojection.py \
  --predictions path/to/model.json --out runs/my_model_reprojection
```

Missing required cases/views score zero and are listed as missing inputs. Unknown
IDs raise errors rather than being silently dropped. All three cases and all six
views remain in the denominator. A reference view completely removed by masks
has no meaningful score: its design and whole-dataset aggregate become `null`,
with `incomplete_reference_support` status.

## Metrics and controls

Precision is the fraction of predicted line length within the tolerance of the
reference; recall is the fraction of reference length within tolerance of the
prediction. Matching uses geometric segments, not sample-to-sample distance or
entity names. Each category is weighted equally within a view, then views within
a design, then designs within the dataset. Report the individual view scores as
well: a height error is intentionally invisible in a footprint-only view.

Missing geometry reduces recall; extra geometry in an evaluated category and
valid region reduces precision. Unsupported categories/regions are reported and
excluded, not certified. Distances for empty predictions are `null`, alongside
zero F1, rather than a misleading zero-mm error. This is boundary agreement,
not instance F1, area IoU, topology validation, or volumetric accuracy.

The included controls build geometric proxies from printed dimensions, while
references are traced from PDF linework. Their rounded dataset macro F1 values
at the frozen pilot tolerance are:

| Control | F1 |
|---|---:|
| Nominal printed-dimension proxies | 100.0% |
| Every Z coordinate ×1.2 | 78.2% |
| Every X coordinate ×1.1 | 65.4% |
| Remove window proxies | 66.7% |
| Empty model | 0.0% |

These numbers validate the scoring pipeline, **not reconstruction quality**.
The nominal distances are not identically zero; 25 mm is only a provisional
tracing tolerance. Run `scripts/evaluate_reprojection.py` to rebuild the
full numerical results and source overlays in `runs/reprojection_pilot/`.

## Next data work

Independently review view pairing, mirrored directions, coordinate origins,
reference lines and dimensional evidence. Correct the curated recipe, freeze a
reviewed annotation version, and hold out entire source designs for evaluation.
The 2025/2026 filename alone does not establish non-overlap with Text2MBL.

Extend references to wall faces, door/window opening topology and real section
boundaries before expanding the geometric claim. Inputs that do not expose a
height or internal feature cannot validate it. A few consistent projections do
not guarantee a unique or correct full 3D model. Revit execution, element types,
editability and room connectivity remain separate checks.
