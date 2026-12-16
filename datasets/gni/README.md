# GNI BIM Dataset

## Source

Zijian Wang, Stefan Fuchs, Jiabin Wu, Sebastian Esser, Tamira Wrabel and André Borrmann (2026). [GNI BIM Dataset](https://doi.org/10.5281/zenodo.19722012), version 1.0.0. Georg Nemetschek Institute, Technical University of Munich. Zenodo. Licensed under [Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/).

The [source archives](raw/) contain 224 IFC files. We projected 217 primary models into 1,228 floor plans. Seven companion structural files are retained for reference. The [model index](../../pipeline/gni_models.json) maps each group to its source files.

## Project data

This dataset contains 1,228 PDF–JSON pairs across 217 source model groups. The `panels/` folder holds the generated floor-plan PDFs. Each PDF has one same-named Text2MBL JSON in `extracted/by_pdf/`.

Each JSON contains a single Text2MBL record. The source layout uses schematic module and room rectangles in millimetres. Unit envelopes come from the simulator's module grouping. When a previously listed unit envelope differs, the original coordinates are retained in `extras.source_unit_coordinates`. Text2MBL represents eligible doors at a fixed width of 810 mm. Door source dimensions and the status of doors that do not fit are recorded in `extras.source_doors`.

The repository checker reported zero errors and 2,463 warnings for the 1,225 scorable records. The offline evaluator accepted all 1,225 when replaying the converted programs with `--method one_shot --coder oracle:0 --planner gold`. This checks evaluation compatibility. Revit execution and text-to-program model accuracy were outside this check.

Three views have no usable floor-area rectangles in the previous MBL and are marked partial and ineligible for scoring. Their JSONs are retained for pairing.

- `MBL20_floor01`
- `MBL135_floor09`
- `MBL150_floor04`

The evaluator reads [`extracted/unseen.json`](extracted/unseen.json), a JSON array of scorable records in the same format as MiC's evaluation split. Rebuild and verify the array from the individual records with the following command from the repository root.

```sh
python3 scripts/export_mbl.py gni
```

Run the repository's offline evaluator with:

```sh
python3 -m framework.eval --data datasets/gni/extracted --split unseen --method one_shot --coder oracle:0 --planner gold
```

## Restore the models

The [raw folder](raw/) contains 15 numbered ZIP parts. From the repository root, run `python3 pipeline/restore_bim.py gni` with Python 3.9 or later. The script reads all parts in order and checks the 224 original files against [bim_sha256.json](bim_sha256.json). It restores the models inside `raw/` and preserves existing files. A different local copy stops the restore for this dataset.
