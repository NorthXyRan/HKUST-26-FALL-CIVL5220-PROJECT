# Generate floor plans on macOS

Run the following from the project root. Each command requires a fresh destination. The exporter checks the expected filenames and verifies that each PDF contains one page with drawing commands before it publishes the output. Existing directories are refused, including the Shaw raw_pdfs directory.

```bash
bash pipeline/bim_mac.sh gni --model 18 --out _local/check/gni
bash pipeline/bim_mac.sh mendeley --out _local/check/mendeley
bash pipeline/bim_mac.sh shaw --out _local/check/shaw
```

Omit `--model 18` to process all 217 GNI groups. Choose a new path for each run. To populate an absent directory such as `datasets/gni/raw_pdfs`, pass that path to `--out`. A full export can take a long time. For a quick Shaw rerun, add `--shaw-cache "_local/bim/shaw_export"`. This optional mode matches the architectural RVT by file hash and redraws the saved vector sheets from that workspace. Neither mode reads the project's PDF files.

## Inputs

See [Dataset sources](../README.md#dataset-sources) for all four datasets. Hong Kong MiC consists of [PDF drawings](../datasets/mic/raw_pdfs/) and skips the model export step.

* GNI has 224 IFC files under `datasets/gni/raw`. The 217 primary models drive the drawings. The seven companion structural files are retained for reference. `gni_models.json` preserves the mapping to MBL numbers. The exporter projects geometry onto storeys, cuts openings and skips empty levels. The expected set has 1,228 views. Source: [Wang et al., GNI BIM Dataset](https://zenodo.org/records/19722012), CC BY 4.0.
* Mendeley has three IFC files under `datasets/mendeley/raw`. MBL0, MBL1 and MBL2 produce 1, 13 and 3 plans respectively. Matching architectural and structural storeys are grouped. Roof views are excluded. Source: [Zhengtao Wang, Mendeley Data, version 1](https://data.mendeley.com/datasets/fm9myphk9g/1), CC BY 4.0.
* Shaw has six supplied RVT files and one coordination NWD under `datasets/shaw/raw`. Only HKUST-SHAW-BKC-AR.rvt supplies the four architectural GBP sheets. The renderer reads the saved drawing data locally. Grid text comes from the source specific mapping in shaw_grids.json. Rendering may differ from Autodesk Revit. The [Shaw README](../datasets/shaw/) identifies the provided files and their roles.

Each dataset includes a bim_sha256.json inventory. The plan_names.json list preserves the expected project filenames. No MBL or JSON annotations are needed to draw geometry.

## Environment

The Mac launcher uses the existing Python 3.12 installation and Cairo on this Mac. It loads the bundled packages in `_local/bim`. The folder `_local/verified_plans` contains 46 GNI, 17 Mendeley and four Shaw test exports. To point it elsewhere set BIM_PYTHON and BIM_WORK. For a separate environment install the packages in bim_requirements.txt and run `python pipeline/bim_to_pdfs.py` with the same arguments. IFC export requires only the first five packages.

Shaw also needs Cairo, [rvt-sheets](https://github.com/baleti/rvt-sheets) at 30cd839f1d8bb3486fbb342b0ab393d02d99f5d3 on PYTHONPATH, and RVT_READER_DIR pointing to [rvt-reader](https://github.com/baleti/rvt-reader) at 9e9019204c313cdaab8c9dcb6eea8a8fc04f036f. The local reader includes a performance change for compressed graphics. The native reader builds temporary indexes and requires several GB of memory. Its first run can take many minutes. Do not delete the local dependency directories while using the launcher.
