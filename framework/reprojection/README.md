# Fixed-frame 3D → 2D evaluation

This module has no third-party dependencies. It evaluates explicitly annotated
linework, not complete BIM validity. The drawing references and evaluation support
must be prepared independently of the candidate model.

```python
from framework.reprojection import project_scene, eval_view, validate_view

validate_view(view)
lines = project_scene(scene, view)
result = eval_view(view, lines)
print(result["macro"]["f1"])  # [0, 1], or None when all reference is masked
```

## Input contract

The projection scene contains `units: "mm"` and `objects`, each with `id`,
`category`, `vertices` (3D mm coordinates), and `faces` (zero-based triangle indices).
Triangles must be nondegenerate and consistently wound; exact duplicate vertices
are welded for topology only. Empty scenes are valid missing predictions.

A view contains:

- `id`, `type` (`plan`, `elevation`, or `section` as descriptive metadata).
- `frame`: `origin_mm`, orthonormal `u`, `v`, and `normal`. A 3D point maps to
  `(dot(point-origin, u), dot(point-origin, v))`. The axes are never fitted to a
  prediction. `normal` may be either sign of `u × v`.
- `projection`: `mode` (`section` or `outline`), `plane_offset_mm` (default zero).
  Section plane: `dot(point-origin, normal) = plane_offset_mm`.
- `annotations`: polylines with `category`, `points_mm` (2D view coordinates),
  and boolean `closed`; reference IDs are optional and never used for scoring.
- `evaluation`: `categories`, `valid_polygons_mm` (nonempty list of simple
  polygons), `ignore_polygons_mm` (optional list), `tolerance_mm`, `sample_step_mm`.

An external Revit/IFC exporter can supply the same list of 2D category polylines
directly to `eval_view`, bypassing the mesh projector. It must use the frozen view
frame and correct cut/visibility settings; no free scale or nonrigid alignment.

## Scores

Each category is clipped to the union of valid polygons minus the union of ignore
polygons. Every remaining segment is sampled at bin midpoints with spacing at most
`sample_step_mm`. Distances are to the other side's actual line segments. Sample
weights equal represented length, so precision/recall measure the fraction of
predicted/reference line length within `tolerance_mm`.

- Missing predictions: recall and F1 are zero. Missing references are never
  skipped merely because the prediction does not contain the object.
- Extra predicted geometry in an evaluated category and valid area reduces
  precision. Out-of-scope categories and line length outside evaluation support
  are reported separately rather than silently treated as validated.
- Macro scores weight active categories equally. A category empty on both sides
  is N/A. A declared category with only false-positive predictions has F1 zero.
- If all reference linework is masked, the entire view is N/A with status
  `unscorable_no_reference_in_support`, never a perfect score.
- Symmetric mean distance is the mean of the two directed, length-weighted means.
  Symmetric P95 is the larger directed, length-weighted 95th percentile. Distances
  are `None` if either side is empty. Never average undefined distances as zero.
- Sampling introduces bounded discretization near tolerance thresholds. Keep the
  same frozen spacing/tolerance for all methods and record them with results.

`macro` and `categories` report precision, recall and F1 in `[0, 1]`. Per-category
results also expose sample counts, total/matched lengths, and distance coverage.

## Limits

Section mode intersects triangle surfaces, including planes coincident with faces.
It does not add background objects or architectural symbols to a section drawing.
Outline mode finds silhouette and open-boundary edges, not all mesh edges, so
triangulation diagonals are excluded. It does **not** perform hidden-surface
removal, including self-occlusion in concave meshes or occlusion across objects.
Use a BIM renderer/exporter for visibility-complete elevations and plans.

Coincident or overlapping projected geometry can hide duplicate 3D objects. These
scores cannot certify element ownership, materials, editability, unseen geometry,
or unique 3D reconstruction. Keep those checks separate from view agreement.
