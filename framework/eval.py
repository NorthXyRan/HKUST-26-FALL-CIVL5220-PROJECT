"""Evaluate a method on Text2MBL briefs, judged against the gold program.

    python -m framework.eval --method ours --llm openai:gpt-4.1 --split test --limit 10
    python -m framework.eval --method search_only --coder oracle:2 --planner gold     # no API key needed
    python -m framework.eval --method ours --data datasets/mic/extracted --split unseen

Per record we judge the final program against the requirement graph derived from the gold
program, plus well-formedness (only violations the gold program does not already have count).
For deliberately incomplete briefs (records with ``extras.omitted``, i.e. d2) the omitted gold
constraints are replaced by their relaxed forms (constraints/relax.py): the brief still names the
room / door / passage, so it must exist where stated, but its exact size or position is free.

Metrics
  success     parses, executes, satisfies every (omission-aware) gold constraint, no new well-formedness violation
  success_full  the same against the full gold constraints (= success for records without omissions)
  gold_sat    fraction of gold constraints satisfied
  iou         Text2MBL-style IoU of module/unit/room boxes matched by name (summed over the split)
  regressions gold constraints that were satisfied before a repair step and broken after it
"""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

from .agents import Coder, GoldPlanner, Ledger, OracleCoder, Planner, Repairer, Rewriter, load_dotenv, make_llm
from .constraints import apply_omissions, derive, norm
from .core import Candidate, evaluate
from .dsl import parse_program
from .orchestrator import PRESETS, Team, rejudge, solve
from .sim import simulate, snapshot_items

DATA = Path("datasets/text2mbl/origin")


def load(split: str, data: Path = DATA) -> list[dict]:
    path = Path(data) / f"{split}.json"
    if not path.exists():
        options = sorted(p.stem for p in Path(data).glob("*.json"))
        raise SystemExit(f"{path} not found; splits in {data}: {options}")
    return json.loads(path.read_text())


def omitted_of(record: dict) -> list[dict]:
    return (record.get("extras") or {}).get("omitted") or []


# --------------------------------------------------------------------------- team
def build_team(args, gold: dict[str, str], ledger: Ledger, omitted: dict[str, list] | None = None) -> Team:
    def llm(spec):
        return make_llm(spec or args.llm)

    coder_spec = args.coder or args.llm
    if coder_spec.startswith("oracle"):
        k = int(coder_spec.partition(":")[2] or 0)
        coder = OracleCoder(gold, k=k, seed=args.seed)
    else:
        coder = Coder(llm(coder_spec), ledger)
    if (args.planner or "") == "gold":
        planner = GoldPlanner(gold, omitted or {})
    else:
        examples = [(r["description"], derive(parse_program(r["code"])[0])) for r in planner_examples()]
        planner = Planner(llm(args.planner), ledger, examples)
    needs_llm = PRESETS[args.method].repair != "none"
    rewriter = Rewriter(llm(args.repairer), ledger) if needs_llm else None
    repairer = Repairer(llm(args.repairer), ledger) if needs_llm else None
    return Team(coder=coder, planner=planner, rewriter=rewriter, repairer=repairer)


def planner_examples(n: int = 2) -> list[dict]:
    """Shortest training records as few-shot examples (never from dev/test)."""
    return sorted(load("train"), key=lambda r: len(r["code"]))[:n]


# --------------------------------------------------------------------------- metrics
def box_iou_terms(pred: Candidate, gold: Candidate) -> tuple[float, float]:
    """Text2MBL IoU terms: name-matched boxes; gold boxes missing from the prediction are skipped."""
    inter = union = 0.0
    p_items, g_items = snapshot_items(pred.snapshot), snapshot_items(gold.snapshot)
    for section in g_items:
        pred_by = {norm(n): (x, y, l, w) for n, x, y, l, w in p_items[section]}
        for n, x, y, l, w in g_items[section]:
            if norm(n) not in pred_by:
                continue
            px, py, pl, pw = pred_by[norm(n)]
            dx = max(0.0, min(x + l, px + pl) - max(x, px))
            dy = max(0.0, min(y + w, py + pw) - max(y, py))
            i = dx * dy
            inter += i
            union += l * w + pl * pw - i
    return inter, union


def judge(record: dict, outcome) -> dict:
    gold_prog, _ = parse_program(record["code"])
    gold_snap = simulate(gold_prog)
    full_cons = derive(gold_prog, gold_snap)
    gold_cons = apply_omissions(full_cons, omitted_of(record))
    gold = evaluate(record["code"], gold_cons)
    gold_wf = {r.cid for r in gold.report.failed if r.cid.startswith("wf:")}
    states = rejudge(outcome, gold_cons)
    final = states[-1]
    cons_ids = {c.cid for c in gold_cons}
    passed = final.report.passed_ids() & cons_ids
    new_wf = {r.cid for r in final.report.hard_failed if r.cid.startswith("wf:")} - gold_wf
    clean = not final.issues and final.snapshot.ok and not new_wf
    full = evaluate(final.lines, full_cons) if len(full_cons) != len(gold_cons) or omitted_of(record) else final
    full_ids = {c.cid for c in full_cons}
    regressions = sum(len((a.report.passed_ids() & cons_ids) - (b.report.passed_ids() & cons_ids))
                      for a, b in zip(states, states[1:]))
    first = states[0]
    inter, union = box_iou_terms(final, gold)
    return {
        "id": record["id"],
        "variant": record["id"].rsplit("_", 1)[-1] if record["id"][-3:-1] == "_d" else "",
        "success": clean and passed == cons_ids,
        "success_full": clean and full.report.passed_ids() & full_ids == full_ids,
        "omitted": len(omitted_of(record)),
        "parse_ok": not final.issues, "exec_ok": final.snapshot.ok,
        "gold_sat": len(passed) / max(1, len(cons_ids)),
        "first_success": (not first.issues and first.snapshot.ok
                          and first.report.passed_ids() & cons_ids == cons_ids),
        "new_wf": len(new_wf), "regressions": regressions, "steps": len(states) - 1,
        "iou_inter": inter, "iou_union": union,
        "final_code": final.code, "runtime_constraints": len(outcome.constraints),
    }


def summarize(rows: list[dict], by_variant: bool = True) -> dict:
    n = len(rows) or 1
    mean = lambda k: sum(r.get(k, 0) for r in rows) / n          # noqa: E731
    out = {
        "n": len(rows),
        "success": round(100 * mean("success"), 1),
        "success_full": round(100 * mean("success_full"), 1),
        "first_success": round(100 * mean("first_success"), 1),
        "gold_sat": round(100 * mean("gold_sat"), 1),
        "iou": round(100 * sum(r["iou_inter"] for r in rows) / max(1e-9, sum(r["iou_union"] for r in rows)), 2),
        "parse_ok": round(100 * mean("parse_ok"), 1),
        "exec_ok": round(100 * mean("exec_ok"), 1),
        "regressions": sum(r["regressions"] for r in rows),
        "records_with_regressions": sum(r["regressions"] > 0 for r in rows),
        "llm_calls": sum(r.get("llm_calls", 0) for r in rows),
        "tokens": sum(r.get("tokens", 0) for r in rows),
        "sim_evals": sum(r.get("sim_evals", 0) for r in rows),
    }
    variants = sorted({r.get("variant", "") for r in rows} - {""})
    if by_variant and len(variants) > 1:
        out["by_variant"] = {v: {k: s[k] for k in ("n", "success", "success_full", "gold_sat", "iou")}
                             for v in variants
                             for s in [summarize([r for r in rows if r.get("variant") == v], False)]}
    return out


# --------------------------------------------------------------------------- main
def run(args) -> dict:
    load_dotenv()
    records = load(args.split, Path(args.data))[: args.limit or None]
    tag = (args.coder or args.llm).replace(":", "-")
    out_dir = Path(args.out) / f"{time.strftime('%Y%m%d-%H%M%S')}_{args.split}_{args.method}_{tag}"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    with (out_dir / "records.jsonl").open("w") as f:
        for i, record in enumerate(records, 1):
            ledger = Ledger()
            # Oracles see only this record's gold: different d2 briefs can be word-for-word identical.
            brief = record["description"]
            team = build_team(args, {brief: record["code"]}, ledger, {brief: omitted_of(record)})
            t = time.time()
            try:
                outcome = solve(record["description"], team, PRESETS[args.method])
                row = judge(record, outcome)
                row.update(trace=outcome.trace, sim_evals=outcome.sim_evals)
            except Exception as exc:          # an API failure on one record must not kill the run
                row = {"id": record["id"], "error": repr(exc), "success": False, "success_full": False, "parse_ok": False,
                       "exec_ok": False, "gold_sat": 0.0, "first_success": False, "new_wf": 0,
                       "regressions": 0, "iou_inter": 0.0, "iou_union": 0.0, "sim_evals": 0}
            usage = ledger.summary()
            row.update(seconds=round(time.time() - t, 2), llm_calls=usage["llm_calls"], tokens=usage["tokens"],
                       llm_seconds=usage["seconds"], llm_by_role=usage["by_role"])
            rows.append(row)
            f.write(json.dumps(row) + "\n")
            if args.verbose:
                print(f"[{i}/{len(records)}] {record['id']}: success={row['success']} gold_sat={row['gold_sat']:.2f}"
                      + (f" ERROR {row['error']}" if "error" in row else ""), flush=True)
    summary = {"method": args.method, "coder": args.coder or args.llm, "planner": args.planner or args.llm,
               "data": str(args.data), "split": args.split, "strategy": asdict(PRESETS[args.method]), **summarize(rows)}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary))
    return summary


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--method", default="ours", choices=sorted(PRESETS))
    ap.add_argument("--llm", default="openai:gpt-4.1", help="default model for every agent")
    ap.add_argument("--coder", help="model spec, or oracle:K (gold code with K injected errors)")
    ap.add_argument("--planner", help="model spec, or 'gold' (requirement graph from the gold program)")
    ap.add_argument("--repairer", help="model spec for Rewriter/Repairer")
    ap.add_argument("--data", default=str(DATA), help="folder holding <split>.json (default: Text2MBL origin)")
    ap.add_argument("--split", default="test", help="train/dev/test for Text2MBL; unseen / all_views for datasets/mic/extracted")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="runs")
    ap.add_argument("-v", "--verbose", action="store_true")
    return ap


if __name__ == "__main__":
    run(parser().parse_args())
