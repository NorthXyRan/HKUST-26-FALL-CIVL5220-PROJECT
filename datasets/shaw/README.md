# HKUST Shaw BIM dataset

The local source set contains six Revit 2020 RVTs and the master coordination NWD. The architectural RVT is the floor-plan source. The master NWD is retained for coordination. File sizes and SHA-256 checksums are recorded in [source_manifest.json](source_manifest.json).

| Path | Contents |
|---|---|
| `raw_models/` | Original RVT and NWD models and any later IFC exports |
| `raw_pdfs/` | Four General Building Plan PDFs rendered locally from the architectural RVT |
| `panels/` | Reserved for future panel derivatives |
| `extracted/by_pdf/` | One Text2MBL JSON per raw PDF, with the same filename stem |
| `extracted/unseen.json` | Evaluator split containing the four Shaw records |

The native model files are stored locally under the repository's BIM ignore rules. The plan set contains sheets 1917/GBP/001 through 1917/GBP/004 for LGF, GF, 1F, and 2F.

The Text2MBL records use analytical floor blocks, one planning unit per floor, and rectangular room zones. The above-ground records use native floor surfaces and geometry recovered from an offline IFC translation. The LGF record uses visible divisions in the embedded plan drawing. Its zones have geometric labels. Source opening geometry is retained in the JSON where it was recovered, and supported placements use the Text2MBL door width of 810 mm.

The repository checker reported zero errors and zero warnings. All four records replayed successfully in the offline evaluator. The layouts are schematic and have not been run in Revit.
