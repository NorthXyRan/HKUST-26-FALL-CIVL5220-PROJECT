# HKUST Shaw BIM dataset

## Source

We used the provided `.rvt` files for HKUST Shaw Auditorium. The [source archive](raw/) contains six Revit 2020 models and one Navisworks coordination file. We generated all four floor plans from the architectural model, `HKUST-SHAW-BKC-AR.rvt`. The [source manifest](source_manifest.json) lists the original filenames, sizes and checksums.

## Project data

| Path | Contents |
|---|---|
| [`raw/`](raw/) | ZIP parts and restored source models |
| `raw_models/` | Legacy local model location used by source_manifest.json |
| `raw_pdfs/` | Four General Building Plan PDFs rendered locally from the architectural RVT |
| `panels/` | Reserved for future panel derivatives |
| `extracted/by_pdf/` | One Text2MBL JSON per raw PDF, with the same filename stem |
| `extracted/unseen.json` | Evaluator split containing the four Shaw records |

The plan set contains sheets 1917/GBP/001 through 1917/GBP/004 for LGF, GF, 1F, and 2F.

The Text2MBL records use analytical floor blocks, one planning unit per floor, and rectangular room zones. The above-ground records use native floor surfaces and geometry recovered from an offline IFC translation. The LGF record uses visible divisions in the embedded plan drawing. Its zones have geometric labels. Source opening geometry is retained in the JSON where it was recovered, and supported placements use the Text2MBL door width of 810 mm.

The repository checker reported zero errors and zero warnings. All four records replayed successfully in the offline evaluator. The layouts are schematic and have not been run in Revit.

## Restore the models

The [raw folder](raw/) contains 19 numbered ZIP parts. From the repository root, run `python3 pipeline/restore_bim.py shaw` with Python 3.9 or later. The script reads all parts in order and checks the 7 original files against [bim_sha256.json](bim_sha256.json). It restores the models inside `raw/` and preserves existing files. A different local copy stops the restore for this dataset.
