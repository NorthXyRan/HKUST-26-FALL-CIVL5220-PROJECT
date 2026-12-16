# From Text to Revit: Layout Repair and Model Refinement for Modular Housing

HKUST · CIVL 5220 · Fall 2026 · Group 9

LIN Fengyan, GAO Yuanyuan, TU Tianyu, CHIU Ka Ho, ZHANG Meng

Our system turns a written housing brief into a modular building layout (MBL) program, checks and repairs the layout, and then adds the fittings to a 3D model.

![Final models of the five dwellings](results/five_scenes/Final_Scenes.jpg)

## Where things are

| Folder | Contents |
|---|---|
| [`framework/`](framework/) | Agents, simulator, verifier, repair loop and 3D model code |
| [`pipeline/`](pipeline/) | Conversion of source drawings into layout records |
| [`scripts/`](scripts/) | Experiments, dataset checks, IFC export and rendering |
| [`datasets/`](datasets/) | MiC, GNI, Mendeley, Shaw and Text2MBL data, each with its own README |
| [`results/`](results/) | Scores reported in the final report and the five furnished models |
| [`deliverables/`](deliverables/) | Final presentation and demo video |
| [`revit/`](revit/) | The original Text2MBL C# library, for reference |
| [`tests/`](tests/), [`docs/`](docs/) | Tests and data format notes |

## Dataset sources

| Dataset | Original source | Files used in this project |
|---|---|---|
| [Hong Kong MiC](datasets/mic/) | Hong Kong Buildings Department lists of [steel](https://www.bd.gov.hk/en/resources/codes-and-references/modular-integrated-construction/mic_steelList.html) and [concrete](https://www.bd.gov.hk/en/resources/codes-and-references/modular-integrated-construction/mic_concreteList.html) MiC systems | 96 general layout PDFs. No Revit models were supplied. |
| [GNI](datasets/gni/) | Wang et al. (2026), [GNI BIM Dataset](https://doi.org/10.5281/zenodo.19722012), Zenodo, version 1.0.0 | 224 IFC files across 217 model groups |
| [Mendeley](datasets/mendeley/) | Zhengtao Wang (2025), [BIM Spatial Models for Construction Dependency Inference and Scheduling Optimization](https://doi.org/10.17632/fm9myphk9g.1), Mendeley Data, version 1 | Three IFC models covering a meeting room, a residential building and a sample project |
| [HKUST Shaw Auditorium](datasets/shaw/) | Provided `.rvt` files for HKUST Shaw Auditorium | Six Revit models and one Navisworks coordination file. The architectural model supplied the four floor plans. |

## Restore the original BIM models

Run `python3 pipeline/restore_bim.py` from the repository root with Python 3.9 or later. Allow 6 GiB of free space after cloning. The script joins split archives and verifies all 234 models using SHA256. Existing files are preserved. To restore just one dataset, append `gni`, `mendeley` or `shaw` to the command. See [BIM export instructions](pipeline/BIM.md) for generating floor plans.

## How it works

1. The [planner and coder](framework/agents/agents.py) extract spatial requirements and write the layout code.
2. The [simulator](framework/sim/) runs the code in Python. The [verifier](framework/constraints/) checks the 2D layout against those requirements.
3. If a check fails, the [repair loop](framework/orchestrator.py) edits only the related statements. It accepts a change only if it fixes at least one failure and introduces none.
4. The [3D model code](framework/model3d/) builds walls, openings and fittings in five rounds and projects each round back into plan for comparison with the source drawing.

Automatic transfer of an accepted layout into Revit is still under development.

## Quick start

Run from the repository root with Python 3.11 or newer.

**Offline repair demo.** Inject two errors into each of three reference programs and repair them without an API key.

```bash
python3 -m framework.eval --method search_only --planner gold --coder oracle:2 --limit 3
```

**Generate from text.** Set `OPENAI_API_KEY` in `.env` to run the agents on one Text2MBL test brief.

```bash
python3 -m framework.eval --method ours --llm openai:gpt-4.1 --limit 1
```

**Tests.**

```bash
uv run --frozen --group dev pytest -q
```

## Reproducing the results

None of these experiments calls a language model.

| Result | Command | Output |
|---|---|---|
| One edit in each of 1,291 programs | `uv run --group dev python scripts/single_edit_experiment.py` | [`single_edit.json`](results/single_edit.json) |
| Repair rules on Text2MBL | `python3 scripts/repair_experiment.py` | [`repair_text2mbl.md`](results/repair_text2mbl.md) |
| Repair rules on Hong Kong MiC layouts | `uv run --group dev python scripts/repair_experiment_mic.py` | [`repair_mic.json`](results/repair_mic.json) |

[`results/five_scenes/`](results/five_scenes/) holds the render, plan overlay, model and IFC file for each refinement round, with all scores in [`five_scene_summary.json`](results/five_scenes/five_scene_summary.json). The drawing readings used to build the three steel models (`steel_MIC0142025_GL.json`) are not included, so those models cannot be rebuilt from the PDF with this repository alone. `scripts/export_bim_ifc.py` needs `ifcopenshell`, and `scripts/render_bim_demo_blender.py` runs inside Blender.

## Data

Text2MBL belongs to its authors. Do not redistribute it. See [Dataset sources](#dataset-sources) and each dataset README for attribution and available license information.
