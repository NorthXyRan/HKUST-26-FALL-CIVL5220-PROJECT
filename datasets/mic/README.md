# Our MiC drawings (Proposal Part 1)

Built by the scripts in `pipeline/`. Run them from the repository root.

| Folder | What it is | Made by | Status |
|---|---|---|---|
| `raw_pdfs/` | 96 general-layout (`_GL`) PDFs of HK BD accepted MiC systems, steel and concrete, 2018–2026 | `pipeline/get_mic.py` | ✅ |
| `panels/` | 621 drawing panels cut from those sheets, plus a `preview.png` per page and `manifest.json`. Still drawings; they mix plans, elevations and sections | `pipeline/split_mic.py` | ✅ (splits are imperfect, e.g. dimension strips can end up as their own panel) |
| `extracted/` | Vision-LLM extraction: layout JSON, then records `{id, description, code, coordinate}` | `pipeline/pdf2json.py` | ⬜ not run yet |

> ⚠️ `pdf2json.py` currently generates C# for a coordinate API (`CreateRoomAtCoordinates`, …) that does **not**
> exist in the Text2MBL library. Before its output is used, `make_record` must emit Text2MBL calls
> (task B4 in docs/PROJECT_LOG.md).

Planned use: the 2025–2026 sheets (7 PDFs) are probably not in Text2MBL's data. They become the leakage-free
"unseen projects" test set after manual checking.

`panels/manifest.json` still records the original absolute input path from CHIU's machine. The per-panel paths
in it are relative and still valid.
