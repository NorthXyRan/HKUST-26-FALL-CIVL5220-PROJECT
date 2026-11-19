"""Paired real-LLM repair comparison; reference programs stay in the final evaluator.

python -m framework.aligned_eval --llm deepseek:deepseek-flash --out runs/aligned_pilot
The output directory must be new: no silent resume, overwrite or cherry-picked retries.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
import subprocess
import time

from .agents import Coder, Ledger, Planner, Repairer, Rewriter, load_dotenv, make_llm
from .brief_eval import score_record  # registers brief-only requirement types BEFORE planning
from .brief_pilot import select
from .budget import BoundedLLM, BudgetExceeded, Limits
from .orchestrator import PRESETS, Team, solve

METHODS = ("one_shot", "single_agent", "unrestricted", "ours")


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def journal(path):
    def append(value):
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n")
    return append


def prepare(brief, llm, ledger):
    """Only takes the brief: neither a record nor reference code can reach agents here."""
    planner = Planner(llm, ledger)
    predicted = planner(brief)
    constraints = [c for c in predicted if c.hard]
    if not constraints:
        raise ValueError("planner produced no usable hard requirements")
    code = Coder(llm, ledger)(brief, constraints)
    return constraints, code, {"rejected": planner.rejected, "assumed_dropped": len(predicted)-len(constraints)}


def usage(calls):
    return {"attempts":len(calls), "successful_calls":sum(c["status"] == "ok" for c in calls),
            "input_tokens":sum(c.get("input_tokens", 0) for c in calls),
            "output_tokens":sum(c.get("output_tokens", 0) for c in calls),
            "charged_tokens":sum(c["charged_tokens"] for c in calls),
            "llm_seconds":round(sum(c["seconds"] for c in calls), 3)}


def compare_record(record, client, limits, out_dir, index):
    rid, brief = record["id"], record["description"]
    folder = out_dir / rid
    folder.mkdir()
    ledger = Ledger()
    shared = BoundedLLM(client, limits, journal=journal(folder / "shared_calls.jsonl"))
    rows = []
    try:
        constraints, initial, planning = prepare(brief, shared, ledger)
    except Exception as exc:
        # Keep every selected record in the denominator. Never fall back to GoldPlanner.
        for method in METHODS:
            row = {"id":rid, "variant":record["extras"]["description_variant"], "method":method,
                   "status":"shared_generation_error", "error_type":type(exc).__name__,
                   "stop_reason":str(exc) if isinstance(exc, BudgetExceeded) else "invalid_planning_or_generation",
                   "score":score_record(record, ""), "runtime_solved":False,
                   "usage":usage(shared.calls), "sim_evals":0, "regressions":0,
                   "shared_calls":len(shared.calls), "initial_sha256":None,
                   "repair_usage":usage([]), "calls":shared.calls}
            write_json(folder / (method + ".json"), row)
            rows.append(row)
        return rows
    write_json(folder / "shared.json", {"constraints":[asdict(c) for c in constraints], "initial_code":initial,
                                        "planning":planning, "calls":shared.calls, "roles":ledger.calls})
    initial_score = score_record(record, initial)  # used only for reporting, never repair
    # Rotate sequential method order by record to reduce systematic service-time bias.
    order = METHODS[index % len(METHODS):] + METHODS[:index % len(METHODS)]
    for method in order:
        bounded = BoundedLLM(client, limits, shared.calls, journal(folder / (method + "_calls.jsonl")))
        role_ledger = Ledger()
        team = Team(coder=None, rewriter=Rewriter(bounded, role_ledger),
                    repairer=Repairer(bounded, role_ledger, constraints))
        started = time.monotonic()
        outcome = solve(brief, team, replace(PRESETS[method], rounds=limits.rounds),
                        shared_constraints=constraints, initial_code=initial, max_sim_evals=limits.simulator)
        final_score = score_record(record, outcome.final.code)
        state_scores = [score_record(record, c.code) for c in outcome.history]
        def failed_ids(s):
            return {x["cid"] for x in s["explicit"]["failed"]}
        regressions = sum(len(failed_ids(b)-failed_ids(a)) for a,b in zip(state_scores,state_scores[1:]))
        status = ("api_error" if outcome.stop_reason.startswith("api_error:") else
                  "accounting_error" if outcome.stop_reason in ("provider_budget_overrun", "missing_provider_usage") else "completed")
        row = {"id":rid, "variant":record["extras"]["description_variant"], "method":method,
               "status":status, "stop_reason":outcome.stop_reason, "runtime_solved":outcome.final.solved,
               "runtime_constraints":len(constraints), "planning":planning,
               "initial_sha256":digest(initial), "constraint_sha256":digest(json.dumps([asdict(c) for c in constraints],sort_keys=True)),
               "initial_score":initial_score, "score":final_score, "final_code":outcome.final.code,
               "trace":outcome.trace, "sim_evals":outcome.sim_evals, "regressions":regressions,
               "usage":usage(bounded.calls), "shared_calls":len(shared.calls),
               "repair_usage":usage(bounded.calls[len(shared.calls):]), "calls":bounded.calls,
               "repair_roles":role_ledger.calls, "repair_wall_seconds":round(time.monotonic()-started,3)}
        write_json(folder / (method + ".json"), row)
        rows.append(row)
        s = final_score["explicit"]
        print(f"{rid} {method}: {s['passed']}/{s['constraints']} explicit; success={s['success']}; "
              f"calls={len(bounded.calls)} sim={outcome.sim_evals} stop={outcome.stop_reason}", flush=True)
    return rows


def summarize(rows, manifest):
    groups = []
    for variant in ("d1", "d2"):
        for method in METHODS:
            rr = [r for r in rows if r["variant"] == variant and r["method"] == method]
            n = len(rr)
            explicit = [r["score"]["explicit"] for r in rr]
            groups.append({"variant":variant, "method":method, "n":n,
                "completed":sum(r["status"] == "completed" for r in rr),
                "explicit_success":sum(r["score"]["explicit"]["success"] and r["status"] == "completed" for r in rr),
                "explicit_passed":sum(s["passed"] for s in explicit),
                "explicit_total":sum(s["constraints"] for s in explicit),
                "explicit_macro_sat":sum(s["satisfaction"] for s in explicit)/n,
                "full_gold_success":sum(r["score"]["full_gold"]["success"] and r["status"] == "completed" for r in rr),
                "false_runtime_success":sum(r["runtime_solved"] and not r["score"]["explicit"]["success"] for r in rr),
                "wellformed_failures":sum(len(s["wellformed_failures"]) for s in explicit),
                "regressions":sum(r["regressions"] for r in rr),
                "attempts":sum(r["usage"]["attempts"] for r in rr),
                "tokens":sum(r["usage"]["input_tokens"]+r["usage"]["output_tokens"] for r in rr),
                "sim_evals":sum(r["sim_evals"] for r in rr)})
    # Shared Planner/Coder physically ran once per record; method costs charge them once per arm.
    physical = []
    for rid in manifest["selected_ids"]:
        rr = [r for r in rows if r["id"] == rid]
        physical.extend(rr[0]["calls"][:rr[0]["shared_calls"]])
        for r in rr:
            physical.extend(r["calls"][r["shared_calls"]:])
    compact = [{k:r[k] for k in ("id","variant","method","status","stop_reason","runtime_solved",
                                "initial_sha256","usage","repair_usage","sim_evals","regressions")}
               | {"explicit_passed":r["score"]["explicit"]["passed"],
                  "explicit_total":r["score"]["explicit"]["constraints"],
                  "explicit_success":r["score"]["explicit"]["success"],
                  "full_gold_success":r["score"]["full_gold"]["success"],
                  "failed_types":[x["type"] for x in r["score"]["explicit"]["failed"]],
                  "wf_types":[x["type"] for x in r["score"]["explicit"]["wellformed_failures"]]}
               for r in rows]
    return {"manifest":manifest, "groups":groups, "physical_api_usage":usage(physical), "rows":compact,
            "scope":"paired repair pilot with common brief-only planner and initial code; not independent end-to-end runs; no Revit/furniture evaluation"}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dataset", type=Path, default=Path("datasets/mic/extracted/unseen.json"))
    ap.add_argument("--llm", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--max-calls", type=int, default=5)
    ap.add_argument("--max-tokens", type=int, default=60000)
    ap.add_argument("--output-tokens", type=int, default=4096)
    ap.add_argument("--sim-evals", type=int, default=400)
    ap.add_argument("--rounds", type=int, default=3)
    args = ap.parse_args()
    if not 1 <= args.workers <= 3:
        ap.error("workers must be between 1 and 3")
    limits = Limits(args.max_calls, args.max_tokens, args.output_tokens, args.sim_evals, args.rounds)
    load_dotenv()
    client = make_llm(args.llm)
    records = select(json.loads(args.dataset.read_text(encoding="utf-8")))
    for r in records:
        score_record(r, "")  # validate annotation interface before any paid call
    sources = sorted(Path("framework").rglob("*.py")) + [Path("pipeline/text2mbl.py")]
    sources += sorted(Path("framework/agents/prompts").glob("*.txt"))
    manifest = {"protocol":"shared_brief_plan_and_initial_v1", "model":args.llm,
                "model_settings":{"temperature":client.temperature, "retries":0, "timeout":client.timeout,
                                  "extra_body":getattr(client,"extra_body",{})},
                "limits":asdict(limits), "workers":args.workers,
                "selected_ids":[r["id"] for r in records],
                "dataset_sha256":hashlib.sha256(args.dataset.read_bytes()).hexdigest(),
                "source_sha256":{str(p).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
                "base_commit":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
                "strategies":{m:asdict(replace(PRESETS[m],rounds=limits.rounds)) for m in METHODS},
                "selection":"same preselected 3 MIC layouts, paired d1/d2; used previously for evaluator controls; not fresh holdout",
                "token_policy":"UTF-8 bytes + 256 reserved for input; actual usage replaces reservation; failures retain reservation; provider overrun invalidates arm",
                "reference_access":"final evaluator only; no reference code, coordinates or omitted metadata in agent prompts",
                "shared_cost":"charged to each arm; physical costs reported separately; equal ceilings, not forced equal spend"}
    args.out.mkdir(parents=True, exist_ok=False)
    write_json(args.out / "manifest.json", manifest)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(compare_record, r, client, limits, args.out, i) for i,r in enumerate(records)]
        rows = [row for future in futures for row in future.result()]
    summary = summarize(rows, manifest)
    write_json(args.out / "summary.json", summary)
    print(json.dumps({"groups":summary["groups"],"physical_api_usage":summary["physical_api_usage"]}),flush=True)


if __name__ == "__main__":
    main()
