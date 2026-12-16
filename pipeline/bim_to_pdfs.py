"""Export BIM floor plans to a fresh output directory. No existing PDFs are replaced."""
import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile

from pypdf import PdfReader

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "datasets"


def verify(paths, expected):
    if {p.name for p in paths} != expected:
        raise ValueError(f"Unexpected floor set: {expected ^ {p.name for p in paths}}")
    for path in paths:
        pages = PdfReader(path).pages
        if len(pages) != 1 or not pages[0].get_contents().get_data().strip():
            raise ValueError(f"Invalid plan: {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=["gni", "mendeley", "shaw"])
    parser.add_argument("--model", type=int, help="Export one IFC group by MBL number")
    parser.add_argument("--out", type=Path, required=True, help="New folder for this export")
    parser.add_argument("--shaw-cache", type=Path, help="Optional prior Shaw SVG export workspace")
    args = parser.parse_args()
    if args.shaw_cache and args.dataset != "shaw":
        parser.error("--shaw-cache applies only to Shaw")
    raw = DATA / args.dataset / "raw"
    out = args.out.absolute()
    if out.exists() or out.is_symlink():
        parser.error(f"Choose a new directory. Already exists: {out}")
    if not raw.is_dir():
        parser.error(f"Missing model directory: {raw}")
    groups = json.loads((HERE / "gni_models.json").read_text())
    count = {"gni": len(groups), "mendeley": 3, "shaw": 0}[args.dataset]
    indexes = range(count)
    if args.model is not None:
        if args.model not in indexes:
            parser.error(f"Invalid model for {args.dataset}")
        indexes = [args.model]
    reference = json.loads((HERE / "plan_names.json").read_text())[args.dataset]
    expected = {name for name in reference if args.model is None or name.startswith(f"MBL{args.model}_")}
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        work = Path(temp)
        dest = work / "pdf"
        dest.mkdir()
        if args.dataset == "shaw":
            # rvt-reader writes its record cache beside its code. Isolate all writes.
            reader = Path(os.environ["RVT_READER_DIR"])
            local = work / "reader"
            local.mkdir()
            for src in reader.glob("*.py"):
                shutil.copy2(src, local)
            os.environ.update(RVT_READER_DIR=str(local), RVT_SHEETS_CACHE=str(work / "cache"),
                              NUMBA_CACHE_DIR=str(work / "numba"), RVT_NOFAST="1", RVT_WORKERS="2")
            import shaw_plans
            shaw_plans.render(raw, dest, args.shaw_cache)
        else:
            import ifc_plans
            for index in indexes:
                if args.dataset == "gni":
                    ifc_plans.process(raw / groups[index]["source"], index, dest)
                else:
                    ifc_plans.mendeley(raw, index, dest)
        plans = sorted(dest.glob("*.pdf"))
        verify(plans, expected)
        out.mkdir()
        for plan in plans:
            plan.rename(out / plan.name)
        print(f"Verified {len(plans)} plans in {out}")


if __name__ == "__main__":
    main()
