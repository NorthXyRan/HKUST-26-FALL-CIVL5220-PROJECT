# Text2MBL gold data

- **Source:** https://github.com/CI3LAB/Text2MBL, commit `f0f6824`, folder `Data_and_code/data/dataset/`.
  Wei & Li (HKU), *Text-to-Code Generation for Modular Building Layouts in BIM*, NeurIPS 2025.
- **Permission:** the upstream repo has no LICENSE file. We have the authors' OK to use the data. Do **not**
  redistribute it outside this private repo.
- **Content:** 198 MiC unit designs from the HK Buildings Department pre-accepted list, each with 2 hand-written
  descriptions, giving 396 records. Split by design into train/dev/test = 276/40/80.
  - `origin/`: code uses named arguments (`new Module(name: "Module 1", point: initial_point, ...)`).
  - `positional/`: the same programs with positional arguments.
- **Record:** `{"id", "description", "code", "coordinate"}`. `coordinate` lists the module, unit and room rectangles
  (x, y = south-west corner, mm).

## Known issues (found 2026-11-11, see docs/PROJECT_LOG.md)

| Records | Problem |
|---|---|
| 36 records that use `new Unit(..., direction, dimensions)` | `coordinate` is wrong. Upstream `coordinate.py` uses the full module size instead of the `dimension` strip. Our simulator follows the C# library by default; `quirks="text2mbl"` reproduces the bug. |
| `concrete_43_d1`, `concrete_43_d2` (train, `origin/`) | `coordinate` belongs to a different design. Code and description agree with each other. |
| `steel_3_d1/d2`, `steel_10_d1/d2` (`positional/`) | Room and unit arguments are swapped, so the code does not compile in C#. |

Check with `python3 scripts/validate_simulator.py -v`.
