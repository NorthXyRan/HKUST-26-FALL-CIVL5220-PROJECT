#!/usr/bin/env python3
"""Score fixed-view projections and write a standalone HTML overlay report.

Without --predictions, evaluate the clearly labelled synthetic pilot controls.
With --predictions, accept {cases: {case_id: {units: 'mm', objects: [...]}}},
or externally exported {cases: {case_id: {views: {view_id: [polylines]}}}}.
Missing cases/views are empty predictions with zero recall, never skipped.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from framework.reprojection import eval_view, project_scene, validate_view  # noqa: E402

DEFAULT_DATA = ROOT / "datasets/mic/reprojection_pilot/annotations.json"


def read_json(path):
    return json.loads(path.read_text())


def validate_dataset(dataset, base):
    if dataset.get("schema_version") != 1 or not dataset.get("cases"):
        raise ValueError("dataset requires schema_version=1 and nonempty cases")
    cases, views = set(), set()
    for c in dataset["cases"]:
        if c["id"] in cases:
            raise ValueError(f"duplicate case {c['id']}")
        cases.add(c["id"])
        source = (ROOT / c["source_pdf"]).resolve()
        if hashlib.sha256(source.read_bytes()).hexdigest() != c["source_sha256"]:
            raise ValueError(f"source SHA256 mismatch: {source}")
        if not c.get("views"):
            raise ValueError(f"case {c['id']} has no reference views")
        for v in c["views"]:
            if v["id"] in views:
                raise ValueError(f"duplicate view {v['id']}")
            views.add(v["id"])
            validate_view(v)
            calib = v["calibration"]
            scale = calib["image_px_per_mm"]
            if isinstance(scale, bool) or not isinstance(scale, (int,float)) or not math.isfinite(scale) or scale <= 0:
                raise ValueError("image_px_per_mm must be finite and positive")
            if calib.get("candidate_fitting_allowed") is not False:
                raise ValueError("pilot requires a frozen source calibration")
            origin = calib.get("image_origin_px")
            if (not isinstance(origin, list) or len(origin) != 2 or
                any(isinstance(x, bool) or not isinstance(x, (int,float)) or not math.isfinite(x) for x in origin)):
                raise ValueError("image_origin_px must be a finite 2-vector")
            for asset, hash_key in [("image","image_sha256"),("reference_overlay","reference_overlay_sha256")]:
                content=(base/v["source"][asset]).read_bytes()
                if hashlib.sha256(content).hexdigest()!=v["source"].get(hash_key):
                    raise ValueError(f"{asset} SHA256 mismatch for {v['id']}")
                if (content[:8]!=b'\x89PNG\r\n\x1a\n' or len(content)<24 or
                    list(struct.unpack('>II',content[16:24]))!=v["source"]["image_size_px"]):
                    raise ValueError(f"{asset} PNG dimensions mismatch for {v['id']}")


def evaluate(dataset, submission):
    submitted = submission.get("cases")
    if not isinstance(submitted, dict):
        raise ValueError("prediction requires cases keyed by case_id")
    expected = {c["id"] for c in dataset["cases"]}
    if set(submitted) - expected:
        raise ValueError(f"unknown prediction case IDs: {sorted(set(submitted)-expected)}")
    results, missing = [], []
    for c in dataset["cases"]:
        scene = submitted.get(c["id"])
        if scene is not None and not isinstance(scene, dict):
            raise ValueError(f"invalid scene for {c['id']}")
        external = scene is not None and "views" in scene
        if external:
            if not isinstance(scene["views"], dict):
                raise ValueError("external views must be a dictionary")
            if set(scene["views"]) - {v["id"] for v in c["views"]}:
                raise ValueError(f"unknown view IDs in {c['id']}")
        view_results = []
        for v in c["views"]:
            absent = scene is None or (external and v["id"] not in scene["views"])
            if absent:
                missing.append(v["id"])
                lines = []
            elif external:
                lines = scene["views"][v["id"]]
            else:
                lines = project_scene(scene, v)
            scored = eval_view(v, lines)
            scored.update(predicted_polylines=lines, input_missing=absent)
            view_results.append(scored)
        scorable = all(v["macro"]["f1"] is not None for v in view_results)
        results.append({"case_id":c["id"], "views":view_results,
                        "macro_f1":sum(v["macro"]["f1"] for v in view_results)/len(view_results) if scorable else None})
    complete = all(c["macro_f1"] is not None for c in results)
    return {"kind":submission.get("kind","user_submission"),
            "annotation_status":dataset.get("status"),
            "score_status":"scored" if complete else "incomplete_reference_support",
            "input_complete":not missing, "missing_view_inputs":missing,
            "expected_cases":len(results), "expected_views":sum(len(c["views"]) for c in results),
            "scorable_views":sum(v["macro"]["f1"] is not None for c in results for v in c["views"]),
            "macro_f1":sum(c["macro_f1"] for c in results)/len(results) if complete else None,
            "aggregation":"equal categories within view, equal views within design, equal designs",
            "cases":results}


def percent(value):
    return "N/A" if value is None else f"{100*value:.1f}%"


def svg_lines(lines, view, color, css_class):
    cal = view["calibration"]
    ox,oy=cal["image_origin_px"];s=cal["image_px_per_mm"]
    elements=[]
    for line in lines:
        if line["category"] not in view["evaluation"]["categories"]:
            continue
        points=[[ox+x*s,oy-y*s] for x,y in line["points_mm"]]
        if line.get("closed"):
            points.append(points[0])
        text=" ".join(f"{x:.3f},{y:.3f}" for x,y in points)
        elements.append(f'<polyline class="{css_class}" points="{text}" fill="none" stroke="{color}" stroke-width="2" vector-effect="non-scaling-stroke"/>')
    return "".join(elements)


def write_report(dataset, runs, base, out, provenance=None):
    out.mkdir(parents=True,exist_ok=True)
    (out/"summary.json").write_text(json.dumps({"dataset":dataset["name"],"claim":dataset["evaluation_claim"],"provenance":provenance or {},"runs":runs},indent=2,allow_nan=False)+"\n")
    esc=html.escape
    options="".join(f'<option value="{i}">{esc(name)}</option>' for i,name in enumerate(runs))
    headings="".join(f'<th>{esc(c["id"])}</th>' for c in dataset["cases"])
    rows=""
    for name,result in runs.items():
        scores="".join(f'<td>{percent(c["macro_f1"])}</td>' for c in result["cases"])
        rows+=f'<tr><td>{esc(name)}</td>{scores}<td><b>{percent(result["macro_f1"])}</b></td><td>{result["scorable_views"]}/{result["expected_views"]}</td><td>{len(result["missing_view_inputs"])}</td></tr>'
    cards=[]
    for ci,c in enumerate(dataset["cases"]):
        for vi,v in enumerate(c["views"]):
            im=base64.b64encode((base/v["source"]["image"]).read_bytes()).decode()
            w,h=v["source"]["image_size_px"]
            shapes=f'<image class="source" href="data:image/png;base64,{im}" width="{w}" height="{h}"/>'
            cal=v["calibration"];ox,oy=cal["image_origin_px"];scale=cal["image_px_per_mm"]
            for field,color in [("valid_polygons_mm","#446adb"),("ignore_polygons_mm","#dd9600")]:
                for poly in v["evaluation"][field]:
                    pts=" ".join(f"{ox+x*scale:.3f},{oy-y*scale:.3f}" for x,y in poly)
                    shapes+=f'<polygon class="support" points="{pts}" fill="{color}" fill-opacity="0.1" stroke="{color}" stroke-dasharray="6 4" vector-effect="non-scaling-stroke"/>'
            shapes+=svg_lines(v["annotations"],v,"#009b76","reference")
            labels=""
            for ri,(name,result) in enumerate(runs.items()):
                r=result["cases"][ci]["views"][vi]
                shapes+=f'<g class="control" data-control="{ri}">'+svg_lines(r["predicted_polylines"],v,"#d72b4b","prediction")+"</g>"
                detail=" · ".join(f'{esc(cat)} F1 {percent(x["f1"])}' for cat,x in r["categories"].items())
                labels+=f'<div class="control score" data-control="{ri}">F1 <b>{percent(r["macro"]["f1"])}</b> · P {percent(r["macro"]["precision"])} · R {percent(r["macro"]["recall"])}<br>{detail}</div>'
            notes="".join(f'<li>{esc(n)}</li>' for n in v.get("notes",[]))
            checks="; ".join(f'{x["printed_mm"]} mm → traced {x["traced_mm"]:.1f} mm' for x in v["calibration"]["vertical_checks"])
            cards.append(f'<article><h2>{esc(v["id"])}</h2>{labels}<svg viewBox="0 0 {w} {h}">{shapes}</svg><details><summary>标定、范围与待复核项</summary><p>{esc(checks)}</p><ul>{notes}</ul><p>未评测：{esc("; ".join(v["unscored_content"]))}</p></details></article>')
    document='''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MiC 回投评测试点</title>
<style>body{font:16px/1.5 system-ui,sans-serif;margin:24px auto;padding:0 20px;max-width:1440px;color:#192b38;background:#f4f7fa}h1{font-size:28px}h2{font-size:16px;overflow-wrap:anywhere}p{max-width:1100px}.notice{background:#fff4dc;padding:16px;border-left:4px solid #bf7f00}.controls{position:sticky;top:0;background:#f4f7faf2;padding:12px 0;z-index:2;display:flex;gap:18px;flex-wrap:wrap}select{font:inherit;padding:5px}table{border-collapse:collapse;background:white;width:100%;font-size:14px}td,th{border:1px solid #d3dce3;padding:8px;text-align:left}.table{overflow:auto}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-top:20px}article{background:white;padding:16px;border:1px solid #d3dce3;border-radius:8px}svg{width:100%;max-height:800px;background:white}.score{min-height:52px}details{font-size:13px}body.no-reference .reference,body.no-prediction .prediction,body.no-source .source,body.no-support .support{display:none}@media(max-width:850px){.grid{grid-template-columns:1fr}}</style>
<h1>MiC：3D 回投二维评测试点</h1>
<p class="notice"><b>标注状态：assistant draft，尚待独立人工复核。</b>演示控制组依据图纸尺寸手工构造三维包络和窗洞代理网格，用于检验评测器；这些分数不是建模 agent 的性能，也不是完整 BIM 质量。只评指定包络／窗口外边界。实体盒子能通过包络检查，内部结构仍未验证。</p>
<p>固定图纸尺度、坐标和视图方向；绿色为参考，红色为模型投影。P/R 按匹配线长计算，25 mm 为试点容差。缺失预测计零分；全部参考被遮罩时为 N/A。轮廓投影尚不处理遮挡消隐。钢结构剖面只评后方窗口投影。</p>
<div class="table"><table><thead><tr><th>输入／控制组</th>HEADINGS<th>设计等权 F1</th><th>可评视图</th><th>缺失输入</th></tr></thead><tbody>ROWS</tbody></table></div>
<div class="controls"><label>比较对象 <select id="control">OPTIONS</select></label><label><input type="checkbox" checked data-layer="reference">参考线</label><label><input type="checkbox" checked data-layer="prediction">预测线</label><label><input type="checkbox" checked data-layer="source">原图</label><label><input type="checkbox" data-layer="support">有效区（蓝）／忽略区（黄）</label></div><div class="grid">CARDS</div>
<script>function update(){const k=document.getElementById('control').value;document.querySelectorAll('[data-control]').forEach(e=>e.style.display=e.dataset.control===k?'':'none')}document.getElementById('control').addEventListener('change',update);document.querySelectorAll('[data-layer]').forEach(e=>e.addEventListener('change',()=>document.body.classList.toggle('no-'+e.dataset.layer,!e.checked)));update();</script></html>'''
    document=document.replace('HEADINGS',headings).replace('ROWS',rows).replace('OPTIONS',options).replace('CARDS',"".join(cards))
    document=document.replace('<h1>','<body class="no-support"><h1>',1)
    if any(r["kind"]!="synthetic_control_not_agent_output" for r in runs.values()):
        document=document.replace('演示控制组依据图纸尺寸手工构造三维包络和窗洞代理网格，用于检验评测器；这些分数不是建模 agent 的性能，也不是完整 BIM 质量。',
                                  '当前显示提交模型的评测结果。参考数据仍为初稿，分数只表示指定图层的一致性，不能代表完整 BIM 质量。')
    (out/"index.html").write_text(document)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset",type=Path,default=DEFAULT_DATA)
    parser.add_argument("--predictions",type=Path,help="3D mesh scenes or externally exported fixed-frame 2D polylines")
    parser.add_argument("--out",type=Path,default=ROOT/"runs/reprojection_pilot")
    args=parser.parse_args()
    dataset=read_json(args.dataset)
    validate_dataset(dataset,args.dataset.parent)
    paths=[args.predictions] if args.predictions else [args.dataset.parent/"controls"/(n+".json") for n in
             ["nominal","height_plus_20pct","width_plus_10pct","missing_windows","empty"]]
    runs={p.stem:evaluate(dataset,read_json(p)) for p in paths}
    provenance={"annotation_sha256":hashlib.sha256(args.dataset.read_bytes()).hexdigest(),
                "prediction_sha256":{p.stem:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
                "code_sha256":{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
                   [Path(__file__).resolve(),ROOT/"framework/reprojection/geometry.py",ROOT/"framework/reprojection/metrics.py"]}}
    write_report(dataset,runs,args.dataset.parent,args.out,provenance)
    for name,r in runs.items():
        print(f"{name}: macro F1={percent(r['macro_f1'])}, views={r['scorable_views']}/{r['expected_views']}, missing inputs={len(r['missing_view_inputs'])}")
    print(f"Report: {args.out/'index.html'}")


if __name__=="__main__":
    main()
