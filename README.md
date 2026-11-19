# Reliable Text-to-Revit Generation for Modular Housing

HKUST · CIVL5220 · Fall 2026 · **Group 9**: LIN Fengyan, GAO Yuanyuan, Tu Tianyu, CHIU Ka Ho, ZHANG Meng

We generate editable Revit models of MiC (modular integrated construction) flats from natural-language briefs.
Our claim is that **dependency-aware local repair** produces more valid models than single-agent and unrestricted-repair
baselines with the same budget. The repair patches only failing statements and their dependents, accepts a patch
only if no previously satisfied constraint breaks, and rolls back otherwise.

📌 **Start here:** [docs/PROJECT_LOG.md](docs/PROJECT_LOG.md) covers what is done, what is not, and who does what next.

---

## Architecture

```
 Part 1 · Data                                    Part 2 · Framework (framework/)
 ─────────────                                    ───────────────────────────────
 HK BD MiC drawings (PDF)                         brief (natural language)
   │ pipeline/get_mic.py                            │
   ▼                                                ▼
 datasets/mic/raw_pdfs                            Planner ✅ ──▶ requirement graph (typed constraints)
   │ pipeline/split_mic.py                          │
   ▼                                                ▼
 datasets/mic/panels                              Coder ✅ ──▶ program = Text2MBL C# subset → AST   dsl/ ✅
   │ pipeline/pdf2json.py                           │
   ▼                                                ▼
 datasets/mic/extracted ✅ ──┐                     Executor ──▶ snapshot           sim/ ✅ (Mac) · revit/ ⬜ (Revit 2025)
   (unseen 2025–26 test set) │                      │
                             ├──▶ evaluation ✅      ▼
 datasets/text2mbl ✅ ───────┘                     Verifier ✅ ── failing constraints ──▶ Repairer ✅
   (396 gold records)                               ▲                                     │ patch
                                                    └──────────── Gate ✅ ◀────────────────┘
                                          accept only if nothing that passed breaks; else roll back; ≤3 rounds
```

Key choices are explained in [docs/framework_design.md](docs/framework_design.md):
- **Action language:** Text2MBL's relational C# API. Calls such as `new Module(..., module: m1, direction: "north")` are
  themselves the dependency graph.
- **No free-form C# from the LLM.** Programs are parsed into an AST. The Python simulator (macOS) and the Revit
  interpreter execute the same AST and emit the same snapshot format.

## Repository map

| Path | What | Status |
|---|---|---|
| `framework/dsl/` | Signature table, parser (named and positional), printer, statement dependency graph | ✅ |
| `framework/sim/` | Geometric simulator (modules, units, rooms, doors, holes, split/merge) and the snapshot format | ✅ reproduces 394/396 gold coordinates (the other 2 are wrong in the gold data) |
| `framework/constraints/` | Verifier: 14 constraint types + 5 well-formedness rules; `derive` builds the requirement graph from a gold program | ✅ |
| `framework/agents/` | LLM layer (OpenAI/Anthropic, no SDK) and the Planner / Coder / Rewriter / Repairer agents, plus offline oracles | ✅ v1, not yet run with a real LLM |
| `framework/core.py`, `repair.py`, `orchestrator.py` | Candidate state; scope / search / gate; one loop with every method as a `Strategy` preset | ✅ |
| `framework/eval.py` | `python -m framework.eval`: runs a method on Text2MBL briefs and judges it against gold | ✅ |
| `framework/reprojection/` | Fixed-frame 3D mesh outline/section projection and 2D line agreement | ✅ pilot; [scope and instructions](docs/reprojection_evaluation.md) |
| `datasets/mic/reprojection_pilot/` | 3 designs / 6 paired views, fixed calibration and traced reference lines | 🟡 assistant drafts, pending independent human review |
| `revit/` | Original Text2MBL C# library (2022); the Revit 2025 bridge goes here | 🟡 [README](revit/README.md) |
| `pipeline/` | Part 1 scripts: download, split, extract and convert BD MiC drawings | ✅ Text2MBL conversion; reviewed source annotations with labelled estimates |
| `datasets/text2mbl/` | Gold data (authors' permission; do not redistribute) | ✅ [README](datasets/text2mbl/README.md) lists known data errors |
| `datasets/mic/` | Our drawings: `raw_pdfs/` → `panels/` → `extracted/` | ✅ 78 briefs / 39 deduplicated schematic layouts; [handoff](datasets/mic/README.md) |
| `scripts/` | `validate_simulator.py` (simulator vs gold), `check_dataset.py` (dataset acceptance), `offline_repair_experiment.py` | ✅ |
| `tests/` | Unit tests, including agents, source-to-Text2MBL conversion, offline curation and reprojection failure cases | ✅ 131 passing: `uv run --group dev pytest` (installs the pipeline deps too) |
| `docs/` | Project log, design, data spec, results, literature notes, course brief, proposal | |
| `_local/` | **Not in git.** Personal or large local files (coursework, Revit models) | |

## Quick start

```bash
uv run --group dev pytest                                   # replay tests also need pipeline dependencies
python3 scripts/validate_simulator.py                       # simulator vs Text2MBL gold
python3 scripts/offline_repair_experiment.py                # repair experiment, no LLM needed (~5 min)
python3 -m framework.eval --method ours --llm openai:gpt-4.1 --limit 10 -v    # needs a key in .env
python3 -m framework.eval --method ours --data datasets/mic/extracted --split unseen --llm <model>   # new-drawings set
```

Methods (`--method`): `one_shot`, `single_agent`, `unrestricted`, `ours`, `ours-no_{gate,scope,search,plan}`, `search_only*`.
API keys go in `.env` (`OPENAI_API_KEY=...` / `ANTHROPIC_API_KEY=...`); git ignores it.

Results so far: [docs/results/offline_repair.md](docs/results/offline_repair.md).
Reprojection pilot: [interactive source overlays and control results](docs/results/reprojection_pilot/index.html).
Run `python scripts/evaluate_reprojection.py --out runs/reprojection_pilot` to reproduce
the synthetic controls, or pass `--predictions path/to/model.json` for model outputs.
These controls validate evaluation behavior; they are not PDF-to-3D agent results.
All data must follow [docs/data_spec.md](docs/data_spec.md); check a dataset file with `python3 scripts/check_dataset.py <file>`.

Part 1 pipeline (run from the repo root): `pip install -r pipeline/requirements.txt`, then
`python pipeline/pdf2json.py --dry-run --limit 1`. The default input is the original sheets and only
2025–2026 MIC groups are selected. Configure `OPENAI_API_KEY` and `OPENAI_MODEL` in `.env` to extract;
`--from-extraction <audit.json>` rebuilds offline. See [docs/data_spec.md](docs/data_spec.md) §6.
The completed MiC set needs no API key to rebuild:

```bash
python scripts/curate_mic.py --source-dir datasets/mic/estimated_extractions --allow-estimates
python scripts/review_mic.py
python scripts/check_dataset.py datasets/mic/extracted/unseen.json
```

`unseen.json` contains 39 deduplicated layout programs with d1/d2 (78 records), reserved for evaluation.
The user authorized plan-proportion estimates for missing measurements; those are labelled in every record.
All files pass the dataset checker with 0 errors / 0 warnings. The review report and layout previews are in
`datasets/mic/extracted/`; native Revit execution and source-design overlap remain separate checks. See
[data spec §7](docs/data_spec.md#7-reviewed-manual-curation-no-extra-api-key).

## Deadlines

| Assessment | Weight | Due | Format |
|---|---:|---|---|
| Group Proposal | 5% | 13 Oct 2026 ✅ | 1 page ([docs/deliverables/proposal.pdf](docs/deliverables/proposal.pdf)) |
| Project Progress Report | 5% | 3 Nov 2026 | Max 10 pages |
| Project Progress Reporting | 3% | **24 Nov 2026**, 11:59pm | 2.5 min, 5 slides |
| In-class Group Presentation | 8% | 15 Dec 2026, 7:00–9:50pm | 10 min incl. Q&A; cover slide and summary slide with title and members |
| Group Report | 8% | 16 Dec 2026, 11:59pm | With Executive Summary |

Course brief and grading: [docs/course/project_description.pdf](docs/course/project_description.pdf).
