# Mendeley BIM Spatial Models

## Source

Zhengtao Wang (2025). [BIM Spatial Models for Construction Dependency Inference and Scheduling Optimization](https://doi.org/10.17632/fm9myphk9g.1), version 1. Mendeley Data. Licensed under [Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/).

The [source archive](raw/) contains three IFC models. We derived one plan from the meeting room, thirteen from the residential building and three from the sample project. We combined architectural and structural levels for the same storey and excluded roof and upper slab views.

## Project data

This dataset contains 17 PDF–JSON pairs across three source model groups. The `panels/` folder holds the generated floor-plan PDFs. Each PDF has one same-named Text2MBL JSON in `extracted/by_pdf/`.

Each JSON contains a single Text2MBL record. The source layout uses schematic module and room rectangles in millimetres. Unit envelopes come from the simulator's module grouping. When a previously listed unit envelope differs, the original coordinates are retained in `extras.source_unit_coordinates`. Text2MBL represents doors at a fixed width of 810 mm. Original door dimensions are recorded in `extras.source_doors`.

The repository checker reported zero errors and 111 warnings. The offline evaluator accepted all 17 records when replaying the converted programs with `--method one_shot --coder oracle:0 --planner gold`. This checks evaluation compatibility. Revit execution and text-to-program model accuracy were outside this check.

The evaluator reads [`extracted/unseen.json`](extracted/unseen.json), a JSON array of scorable records in the same format as MiC's evaluation split. Rebuild and verify the array from the individual records with the following command from the repository root.

```sh
python3 scripts/export_mbl.py mendeley
```

Run the repository's offline evaluator with:

```sh
python3 -m framework.eval --data datasets/mendeley/extracted --split unseen --method one_shot --coder oracle:0 --planner gold
```

## Restore the models

The [raw folder](raw/) contains a single ZIP. From the repository root, run `python3 pipeline/restore_bim.py mendeley` with Python 3.9 or later. The script reads all parts in order and checks the 3 original files against [bim_sha256.json](bim_sha256.json). It restores the models inside `raw/` and preserves existing files. A different local copy stops the restore for this dataset.
