# Our MiC drawings (Proposal Part 1)

## Source

The Hong Kong Buildings Department publishes the general layout drawings in its [List of Steel MiC Systems](https://www.bd.gov.hk/en/resources/codes-and-references/modular-integrated-construction/mic_steelList.html) and [List of Concrete MiC Systems](https://www.bd.gov.hk/en/resources/codes-and-references/modular-integrated-construction/mic_concreteList.html). The [96 source PDFs](raw_pdfs/) comprise 55 steel and 41 concrete drawings collected with [get_mic.py](../../pipeline/get_mic.py). No Revit models accompanied these drawings.

We reviewed 28 pages from seven PDFs and annotated 45 residential plans. After accounting for repeated and rotated plans, 39 distinct layouts remained.

## Project data

The completed handoff is **`extracted/unseen.json`: 78 records, representing 39 deduplicated layout programs**.
Each layout has a detailed d1 and deliberately incomplete d2, sharing the same Text2MBL code and simulated
coordinates. It is the new-project evaluation set; keep these MIC groups separate from training.

We added estimates after the initial transcription on 18 November 2026. Printed/derived module
values, seven dimensioned bathroom rectangles and two dimensioned entrance openings are preserved.
Unmeasured room envelopes, module depths and opening geometry are labelled estimates, with source evidence
and the original incomplete transcription retained. These are schematic layout targets, without a measured
error bound. Native Revit execution has not been performed.

| Folder | Contents |
|---|---|
| `raw_pdfs/` | 96 HK BD accepted MiC general-layout PDFs, 2018–2026 |
| `panels/` | Not stored. `python pipeline/split_mic.py` rebuilds the 621 drawing panels and page previews from `raw_pdfs/` |
| `manual_extractions/` | Initial 7 source audits / 28 pages, with unknown dimensions retained as null |
| `estimated_extractions/` | Completed annotations for 45 drawn residential views, including duplicates/rotations; per-object basis/evidence, room/unit semantics and original transcriptions |
| `extracted/` | Usable Text2MBL records, source review, validation report and layout preview |

Run from the repository root, with the pipeline dependencies installed:

```bash
python scripts/curate_mic.py --source-dir datasets/mic/estimated_extractions --allow-estimates
python scripts/review_mic.py
python scripts/check_dataset.py datasets/mic/extracted/unseen.json
```

No extra API key is needed. The optional automatic `pipeline/pdf2json.py` vision route still requires one.
The curator verifies the original PDF hashes and reproduces the final records from the saved annotations.
Run all seven audit files together: the aggregate files contain only the current invocation's records.

| Handoff file | Use |
|---|---|
| [`extracted/unseen.json`](extracted/unseen.json) | Recommended aggregate: 39 distinct programs within their MIC groups × d1/d2 = 78 records |
| [`extracted/unseen_by_mic/`](extracted/unseen_by_mic/) | The same records in six MIC files; keep each file together when partitioning |
| [`extracted/all_views.json`](extracted/all_views.json) | All 45 drawn views × d1/d2 = 90 records, including six duplicate programs; provenance/review use |
| [`extracted/layout_review.html`](extracted/layout_review.html) | Visual simulator previews, source-PDF links, d1/d2 and code |
| [`extracted/validation_report.json`](extracted/validation_report.json) | Checker results, source fingerprints, preservation checks and scope |
| [`extracted/source_review_report.json`](extracted/source_review_report.json) | Page/view review decisions and excluded nonresidential views |

`geometry_reviewed.json` is a compatibility copy of `all_views.json`. `needs_completion.json` reports zero
unresolved residential views under the authorized estimation policy; `drafts_known_geometry.json` is empty.
The strict alternative can still be reproduced separately, without overwriting the completed handoff:

```bash
python scripts/curate_mic.py --output _local/mic_strict_review
```

That alternative contains 82 partial records and no complete records. The checker rejects partial/empty
datasets for acceptance. The strict original source audits are retained for comparison.

| MIC group | Drawn residential views | Distinct program layouts | Final d1/d2 records |
|---|---:|---:|---:|
| concrete_MIC0182025 | 2 | 2 | 4 |
| concrete_MIC0192025 | 2 | 2 | 4 |
| steel_MIC0012025 | 8 | 8 | 16 |
| steel_MIC012026 | 2 | 2 | 4 |
| steel_MIC0142025 | 5 | 5 | 10 |
| steel_MIC032026 | 26 | 20 | 40 |
| **Total** | **45** | **39** | **78** |

All eight delivered aggregate/MIC dataset files pass `scripts/check_dataset.py`: **0 errors, 0 warnings**.
`scripts/review_mic.py` additionally checks source hashes, original transcriptions, preserved dimensioned
geometry, d1/d2 consistency, exact rebuilding and the MIC partition. Passing these checks establishes
internal consistency of the schematic targets; estimates are not claimed to be exact source measurements.

The office-only `steel_MIC022026` PDF is reviewed and excluded. Management, fire-control and security rooms
in `steel_MIC032026` are also excluded. Public corridors, fixtures and windows are outside the room-level
targets. Balcony exclusions use `Unit.direction`; physical module joints remain. Door centres follow the
reviewed annotations, while widths use Text2MBL's fixed 810 mm family and original widths remain in extras.
Interfaces drawn closed stay closed; no passage is added merely to force connectivity.

Before claiming source-design independence from Text2MBL, confirm overlap against the authors' MIC mapping;
a 2025/2026 acceptance filename can contain an older design. Both descriptions and repeated/rotated views of
one MIC belong together. For d2, `extras.omitted` lists omitted constraints; the evaluator scores d2
omission-aware (omitted constraints become relaxed `room_in` / `door_on` / `hole_on`) and also reports
full-gold `success_full`:

```bash
python -m framework.eval --data datasets/mic/extracted --split unseen --method ours --llm <model>
```

Note: 3 groups (6 records) of d2 briefs are word-for-word identical while their programs differ; the
omission-aware score is the meaningful one for them.

Details: [data spec](../../docs/data_spec.md).
