# Text-to-MBL for Modular Housing

HKUST · CIVL 5220 · Fall 2026 · Group 9

LIN Fengyan, GAO Yuanyuan, TU Tianyu, CHIU Ka Ho, ZHANG Meng

This repository implements the layout stage of our Text-to-Revit project. It turns a housing brief into a modular building layout (MBL) program using a restricted C# API.

## How it works

1. The [planner and coder](framework/agents/agents.py) extract spatial requirements and write the layout code.
2. The [simulator](framework/sim/) runs the code in Python. The [verifier](framework/constraints/) checks the resulting 2D layout against those requirements.
3. If a check fails, the [repair loop](framework/orchestrator.py) uses code dependencies to target local edits. It accepts a change only if it fixes at least one failure and introduces none.

The full project uses the verified layout to build a Revit shell and add the requested fittings. The Revit integration and fit-out agent live outside this repository. The [original C# library](revit/) is included for reference.

## Quick start

Run from the repository root with Python 3.11 or newer.

**Offline repair demo** — Inject two errors into each of three reference programs and run local search without an API key.

```bash
python3 -m framework.eval --method search_only --planner gold --coder oracle:2 --limit 3
```

**Generate from text** — Set `OPENAI_API_KEY` in `.env` to run the agents on one Text2MBL test brief.

```bash
python3 -m framework.eval --method ours --llm openai:gpt-4.1 --limit 1
```

Each run writes the final code and repair trace to `runs/<run>/records.jsonl` and aggregate metrics to `summary.json`. Run the tests with `uv run --frozen --group dev pytest -q`.

## Data and evaluation

- [Text2MBL](datasets/text2mbl/) provides the benchmark briefs and reference programs. Do not redistribute this dataset.
- [Data preparation](pipeline/) converts source drawings into layout records. See the [MiC dataset](datasets/mic/) for examples.
- [Evaluation scripts](scripts/) cover layout checks and repair experiments. The [3D projection evaluator](framework/reprojection/) compares projected model lines with annotated 2D drawings.
