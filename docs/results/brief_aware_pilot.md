# Brief-aware Snapshot evaluation pilot

2026-11-19. Synced team main at `b0383ff372cfe4929dbec4df5e093143ae68cb7c`.

## Result

The existing record schema, Text2MBL parser, simulator, Snapshot (mm), constraint registry and Candidate/Report now feed a brief-aware scoring path. No Revit, API calls, model training or furniture assumptions were used. This replaces the need to convert this dataset into the separate polygon evaluator.

Three layout pairs selected before scoring: first eligible layout in each of the first three lexicographically sorted MIC groups (a positioned door is required for the shift control). Six records, five conditions each, 30 diagnostic evaluations:

| Source layout | d1 explicit checks | d2 explicit checks | Gold constraints |
|---|---:|---:|---:|
| concrete_MIC0182025 p001 l01 | 10 | 8 | 7 |
| concrete_MIC0192025 p001 l01 | 24 | 22 | 19 |
| steel_MIC0012025 p001 l01 | 9 | 8 | 7 |

See `brief_aware_pilot.json` for exact IDs, actual counts and dataset/evaluator hashes; the machine file is authoritative.

| Condition | d1 explicit success | d2 explicit success | Full-gold success |
|---|---:|---:|---:|
| Gold program replay | 3/3 | 3/3 | 6/6 |
| One door moves 150 mm along its original host wall | 0/3 | **3/3** | 0/6 |
| First module length increases 1000 mm | 0/3 | 0/3 | 0/6 |
| Delete a required room | 0/3 | 0/3 | 0/6 |
| Empty program | 0/3 | 0/3 | 0/6 |

These are actual executions on the delivered data, but **diagnostic controls, not agent-generation accuracy**. Gold replay is deliberately a positive control. Door changes are chosen by geometric wall fit, not by searching for favorable evaluation scores. Detailed submitted programs and reports remain in ignored `runs/brief_pilot/details.json`.

## d1/d2 contract

`extras.omitted` stores whole gold constraints, while the controlled d2 wording retains some information. Simply removing those constraints would lose room existence/host and door/passage wall requirements. `framework.brief_eval.requirement_sets` therefore:

1. Rebuilds the controlled descriptions and omission metadata with the team's converter and rejects mismatches. It does not pretend to parse arbitrary free-form briefs.
2. Keeps the non-omitted constraints.
3. Downgrades omitted room geometry to named room/host membership; geometric well-formedness is still checked independently.
4. Downgrades omitted opening geometry to opening existence on its named host and side, retaining `subjects`/`sids` for feedback.
5. Preserves explicit module origins, and d1 open/enclosed boundary facts that legacy `derive` does not encode.
6. Reports full-gold reconstruction separately. It never uses omitted exact dimensions as d2 explicit requirements.

`explicit.success` also requires parse/execute success and zero current well-formedness failures. Unlike legacy scoring, it does not excuse a defect just because the gold has it. `full_gold` refers to the existing derived constraint set, not every possible fact in the original drawing. Names and host ownership follow the team's conventions; this is not semantic equivalence checking across arbitrary renamed programs. Opening count multiplicity, comprehensive physical usability and negative requirements are not established by the current constraint set.

Reference code is organizer-side evaluation metadata. It must not be passed to the generation agent except in explicitly labelled oracle controls. The published sample geometries remain `schematic_estimated`; this experiment does not independently verify drawing accuracy or overlap with Text2MBL training data. Room regions may be `whole` or `remainder`; no bounding-box area is reported as net usable floor area. Furniture, clear circulation, door swings, actual BIM execution and subjective quality remain unassessed.

## Usage

Run from the team repo root, using its existing Python dependencies:

```bash
python -m framework.brief_pilot --controls --out runs/brief_pilot
python scripts/check_dataset.py datasets/mic/extracted/unseen.json
python -m pytest tests/test_brief_eval.py tests/test_framework.py tests/test_sim.py tests/test_dsl.py -q
```

Score externally generated programs without invoking a model:

```bash
python -m framework.brief_pilot --predictions predictions.json --out runs/brief_predictions
```

`predictions.json` maps the six selected record IDs to code strings. Missing selected records are scored as empty programs and stay in the denominator; unknown IDs are rejected. For arbitrary individual records call `score_record(record, predicted_code)` directly. Reference data and predictions remain separate.

The existing orchestration CLI now supports `--dataset` and includes `brief_evaluation` in each scored record and `brief_by_variant` in summaries:

```bash
python -m framework.eval --dataset datasets/mic/extracted/unseen.json \
  --method one_shot --coder oracle:0 --planner gold --limit 6 --out runs/brief_integration
```

This integration smoke test ran 6 records, all passed, with **0 LLM calls / 0 tokens**. The first six dataset records differ from the balanced three-MIC diagnostic selection. Legacy top-level `success`, `gold_sat`, and `iou` retain their historical meaning; use `brief_by_variant.*.explicit_success` for brief fulfillment. Error records stay in the per-variant denominator and `unscored_errors` is reported. `--dataset` overrides input selection; the old `split` label remains diagnostic only. This change scores final agent output; it does not automatically reconfigure the Planner or repair gate with evaluator gold annotations.

## Validation and remaining work

37 targeted tests passed, including all 78 current d1/d2 gold replays, paired perturbations, metadata drift rejection, unsupported text rejection, preserved d2 door side, d1 openness and absolute origin. Dataset checker: 78 records, 0 errors, 0 warnings. Full rendering/curation suite was not rerun because source PDFs and all extraction assets were not needed in this sparse checkout.

Next: run actual generator outputs with the paired briefs and report model performance separately from these controls. Free-form paraphrases need independent structured requirement annotations rather than loosening metadata checks. Changes based on these three layouts make them development/regression cases; reserve other MIC groups for later evaluation.
