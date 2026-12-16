#!/usr/bin/env python3
"""Export and validate individual or staged model3d IFC4 files."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--model", type=Path, help="Path to a single model.json")
    modes.add_argument("--batch-root", type=Path, help="Export every model.json under this path")
    parser.add_argument("--out", type=Path, help="IFC output for a single model")
    parser.add_argument("--model-id", help="Override the project/building ID for a single model")
    parser.add_argument("--report", type=Path, help="Write a summary JSON for all requested exports")
    parser.add_argument("--source-manifest", type=Path, help="Read source PDF metadata from five_scene_summary.json")
    args = parser.parse_args()
    if args.batch_root is not None and (args.out is not None or args.model_id is not None):
        parser.error("--out and --model-id require --model")
    if args.model is None:
        targets = [(p, p.with_suffix(".ifc")) for p in sorted(args.batch_root.rglob("model.json"))]
        if not targets:
            parser.error(f"No model.json files found in {args.batch_root}")
    else:
        targets = [(args.model, args.out or args.model.with_suffix(".ifc"))]

    metadata = {}
    if args.source_manifest:
        try:
            manifest = json.loads(args.source_manifest.read_bytes())
            for scene in manifest["scenes"]:
                properties = {key: scene.get(key) for key in ("id", "source_pdf", "source_sha256", "page", "sheet")}
                for round_info in scene["rounds"]:
                    path = Path(round_info["model"]).resolve()
                    revision = {key: round_info.get(key) for key in ("round", "changes")}
                    metadata[path] = {**properties, "revision": revision}
        except (OSError, KeyError, ValueError) as error:
            parser.error(f"Invalid source manifest: {error}")

    try:
        from framework.model3d.ifc_export import export_ifc
    except ModuleNotFoundError as error:
        if error.name != "ifcopenshell":
            raise
        parser.exit(2, "Install IfcOpenShell with python -m pip install ifcopenshell==0.9.0.post1\n")

    exports = []
    for model_path, output_path in targets:
        record = {
            "model": str(model_path), "ifc": str(output_path),
            "validation": str(output_path.with_name("ifc_validation.json")),
            "pass": False,
        }
        exports.append(record)
        try:
            report = export_ifc(
                model_path, output_path, args.model_id, source_metadata=metadata.get(model_path.resolve()),
            )
        except (OSError, KeyError, ValueError, RuntimeError) as error:
            print(f"{model_path} failed: {error}", file=sys.stderr)
            record["error"] = str(error)
            continue
        record.update({name: report[name] for name in (
            "model_id", "round", "pass", "schema", "source_pdf", "source_page", "source_objects", "ifc_products",
            "ifc_class_counts", "closed_source_meshes", "source_triangles", "rendered_triangles",
            "max_coordinate_or_bounds_error_mm", "schema_issues", "ifc_sha256",
            "opening_voids", "opening_fills", "unresolved_openings",
        )})
        if not report["pass"]:
            print(f"{model_path} failed IFC schema validation. See {record['validation']}.", file=sys.stderr)
            continue
        print(f"{output_path}  {report['source_objects']} meshes  {report['ifc_products']} IFC products")
    passed = sum(row["pass"] for row in exports)
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        summary = {"files": len(exports), "passed": passed, "failed": len(exports) - passed, "exports": exports}
        args.report.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return int(passed != len(exports))


if __name__ == "__main__":
    raise SystemExit(main())
