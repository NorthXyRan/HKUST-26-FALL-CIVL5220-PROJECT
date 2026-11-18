#!/usr/bin/env python3
"""Build a reproducible, assistant-drafted six-view pilot from two original PDFs.

This is a curated annotation recipe, not automatic ground-truth extraction.
Coordinates below were inspected on original pages rendered at 2 pixels/PDF point.
Printed dimensions establish the fixed scale; tracing is schematic, pending human
review (the concrete sheet explicitly says to follow figured dimensions).

Requires Pillow and pypdfium2, from pipeline/requirements.txt.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "datasets/mic/reprojection_pilot"


def rectangle(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def box(ident, category, x0, y0, z0, x1, y1, z1):
    """Independent synthetic solid fixture, not reconstructed BIM geometry."""
    return {"id": ident, "category": category,
            "vertices": [[x0,y0,z0],[x1,y0,z0],[x1,y1,z0],[x0,y1,z0],
                         [x0,y0,z1],[x1,y0,z1],[x1,y1,z1],[x0,y1,z1]],
            "faces": [[0,2,1],[0,3,2],[4,5,6],[4,6,7],[0,1,5],[0,5,4],
                      [1,2,6],[1,6,5],[2,3,7],[2,7,6],[3,0,4],[3,4,7]]}


def build(out=DEFAULT_OUT):
    from PIL import Image, ImageDraw, ImageFont
    import pypdfium2 as pdfium

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    images, hashes = {}, {}
    for stem in ["concrete_MIC0182025_GL", "steel_MIC0142025_GL"]:
        path = ROOT / "datasets/mic/raw_pdfs" / (stem + ".pdf")
        hashes[stem] = hashlib.sha256(path.read_bytes()).hexdigest()
        with pdfium.PdfDocument(path) as pdf:
            page = pdf[0]
            bitmap = page.render(scale=2)
            images[stem] = bitmap.to_pil().convert("RGB").copy()
            bitmap.close()
            page.close()

    cases = []
    def case(ident, stem, variant, dimensions):
        c = {"id": ident, "source_design_id": stem, "variant": variant,
             "source_pdf": f"datasets/mic/raw_pdfs/{stem}.pdf", "source_sha256": hashes[stem],
             "split": "pilot_development_not_held_out_test", "annotation_status": "assistant_draft",
             "human_reviewed": False, "annotation_version": "0.1.0", "annotator": "Codex",
             "printed_dimensions_mm": dimensions, "views": []}
        cases.append(c)
        return c

    def view(c, suffix, kind, crop, anchor_px, width_px, width_mm, frame,
             traced, height_check=None, panel=None, notes=None):
        stem = c["source_design_id"]
        ident = c["id"] + "__" + suffix
        # One uniform scale from the printed horizontal dimension. Vertical
        # dimensions are an independent check, never a separate fitted scale.
        pixel_per_mm = width_px / width_mm
        ox, oy = anchor_px
        def to_mm(points):
            return [[round((x-ox)/pixel_per_mm, 3), round((oy-y)/pixel_per_mm, 3)] for x,y in points]
        annotations = [{"id": ident+"__"+name, "category": category, "closed": True,
                        "points_mm": to_mm(points), "source_points_pt": [[x/2,y/2] for x,y in points],
                        "basis": "assistant_traced_source_pdf", "evidence": evidence}
                       for name,category,points,evidence in traced]
        all_points = [p for a in annotations for p in a["points_mm"]]
        # Explicit generous support includes likely displaced/extra predictions;
        # it is independent of the submitted model and is drawn in the report.
        minx,miny = min(p[0] for p in all_points)-500, min(p[1] for p in all_points)-500
        maxx,maxy = max(p[0] for p in all_points)+1000, max(p[1] for p in all_points)+1500
        im = images[stem].crop(crop)
        asset = "images/"+ident+".png"
        (out/"images").mkdir(exist_ok=True)
        im.save(out/asset)
        annotated = im.copy()
        draw = ImageDraw.Draw(annotated)
        colors = {"module_envelope":"#009b76", "window_opening":"#c132a2"}
        for _,category,points,_ in traced:
            q = [(x-crop[0],y-crop[1]) for x,y in points]
            draw.line(q+[q[0]],fill=colors[category],width=3)
        overlay = "images/"+ident+"__reference.png"
        annotated.save(out/overlay)
        checks = []
        if height_check:
            lo,hi,expected = height_check
            checks.append({"axis":"v", "source_span_px_at_2x":abs(hi-lo),
                           "printed_mm":expected, "traced_mm":round(abs(hi-lo)/pixel_per_mm,3),
                           "residual_mm":round(abs(hi-lo)/pixel_per_mm-expected,3)})
        v = {"id":ident, "type":kind, "source":{"page":1, "panel_index":panel,
             "crop_bbox_pt":[x/2 for x in crop], "image":asset, "reference_overlay":overlay,
             "image_size_px":list(im.size),
             "image_sha256":hashlib.sha256((out/asset).read_bytes()).hexdigest(),
             "reference_overlay_sha256":hashlib.sha256((out/overlay).read_bytes()).hexdigest()}, "frame":frame,
             "projection":{"mode":"outline", "plane_offset_mm":0},
             "calibration":{"method":"printed_horizontal_dimension_uniform_scale",
                "image_origin_px":[ox-crop[0],oy-crop[1]], "source_origin_pt":[ox/2,oy/2],
                "image_px_per_mm":pixel_per_mm, "pdf_pt_per_mm":pixel_per_mm/2,
                "dimension_anchors_pt":[[ox/2,oy/2],[(ox+width_px)/2,oy/2]],
                "printed_width_mm":width_mm, "vertical_checks":checks,
                "candidate_fitting_allowed":False},
             "annotations":annotations, "evaluation":{"categories":list(dict.fromkeys(a["category"] for a in annotations)),
                "valid_polygons_mm":[rectangle(minx,miny,maxx,maxy)], "ignore_polygons_mm":[],
                "tolerance_mm":25, "sample_step_mm":10},
             "unscored_content":["text, dimensions, title blocks and fixtures", "wall thickness and internal topology",
                                 "door swings, window mullions, finishes and hidden geometry"],
             "notes":notes or []}
        c["views"].append(v)

    for variant,W,plan_crop,plan_origin,elev_crop,elev_origin,px_width,wx in [
        ("A",2985,[1100,480,1900,1460],[1239,1402],[1090,1920,1640,2500],[1239,2429],339,
         [[1267,2294,1347,2110],[1356,2294,1556,2110]]),
        ("B",3000,[2440,480,3090,1460],[2668,1402],[2450,1920,3090,2500],[2668,2429],340,
         [[2690,2294,2788,2110],[2797,2294,2985,2110]])]:
        c=case("concrete0182025_"+variant,"concrete_MIC0182025_GL",variant,
               {"plan_width":W,"plan_depth":6000,"elevation_height":3140,
                "vertical_chain":[90,1100,1185,440,325]})
        x,y=plan_origin
        view(c,"plan","plan",plan_crop,plan_origin,px_width,W,
             {"origin_mm":[0,0,0],"u":[1,0,0],"v":[0,1,0],"normal":[0,0,1]},
             [("outline","module_envelope",rectangle(x,y,x+px_width,721),
               f"Printed overall width {W} and depth 6000; dimensioned rectangular envelope, not wall linework.")],
             [721,y,6000],1 if variant=="A" else 2,
             ["Footprint envelope projection; no arbitrary plan cut height is inferred.",
              "Source says DO NOT SCALE; tracing is schematic and provisional. Printed dimensions take precedence.",
              "A/C equipment and protruding architectural-fin geometry are outside this envelope-only scope."])
        x,y=elev_origin
        refs=[("outline","module_envelope",rectangle(x,y,x+px_width,2073),
               "Printed elevation chain 90+1100+1185+440+325=3140; fin outline simplified to dimensioned envelope.")]
        for i,(x0,y0,x1,y1) in enumerate(wx,1):
            refs.append((f"window{i}","window_opening",rectangle(x0,y0,x1,y1),
                         "Outer window-group boundary; sill chain 90+1100=1190, height 1185+440=1625; mullions excluded."))
        view(c,"elevation_A","elevation",elev_crop,elev_origin,px_width,W,
             {"origin_mm":[W,6000,0],"u":[-1,0,0],"v":[0,0,1],"normal":[0,1,0]},
             refs,[2073,y,3140],3 if variant=="A" else 4,
             ["View A looks toward -Y: its horizontal axis is -X. Fin and bathroom position confirm the reversal.",
              "Z=0 is the bottom of the dimensioned elevation; it is not an assumed finished-floor datum.",
              "Only envelope and outer window-group contours are evaluated; no glazing/material assessment."])

    c=case("steel0142025_A","steel_MIC0142025_GL","A (not mirrored A/R)",
           {"plan_width":2800,"plan_depth":4600,"sfl_to_head_dimension":2648,
            "window_height":1600,"window_sill_above_sfl":1000,"window_widths":[734,1594]})
    view(c,"plan","plan",[730,70,1390,850],[866,725],318,2800,
         {"origin_mm":[0,0,0],"u":[1,0,0],"v":[0,1,0],"normal":[0,0,1]},
         [("outline","module_envelope",rectangle(866,725,1184,204),
           "Overall plan 2800 x 4600; vertical printed chain 185+1898+82+2293+142=4600.")],
         [204,725,4600],1,["Footprint only; door gaps, wall thickness, rooms and A/C are not evaluated."])
    cut_y=round((725-316)/(318/2800),3)
    view(c,"section_2_background","section",[710,980,1410,1530],[866,1396],318,2800,
         {"origin_mm":[0,cut_y,0],"u":[1,0,0],"v":[0,0,1],"normal":[0,-1,0]},
         [("window1","window_opening",rectangle(889,1282,972,1101),"Printed width 734 and height 1600; bottom 1000 above SFL. Horizontal placement is schematic pending review."),
          ("window2","window_opening",rectangle(981,1282,1163,1101),"Printed width 1594 and height 1600; bottom 1000 above SFL. Horizontal placement is schematic pending review.")],
         [1095,1396,2648],2,
         ["Section 2 looks toward +Y, with Z=0 at SFL. Plan section line traced at source y=316 px (2x rendering).",
          "Only visible BACKGROUND window contours are evaluated using orthographic outline. These windows lie behind the cut plane; this is not a cut-surface comparison.",
          "2648 is an SFL-to-head dimension, not overall module solid height. Neither the enclosing solid nor floor/ceiling thickness is scored in this view.",
          "The section line location is schematic; future true-section annotations require human confirmation."])

    dataset={"schema_version":1,"name":"MiC six-view reprojection pilot",
             "status":"assistant_draft_pending_independent_human_review",
             "evaluation_claim":"Geometric consistency of annotated envelopes/window-group contours only; not complete BIM or 3D correctness.",
             "tolerance_note":"25 mm is a pilot tracing tolerance, not an engineering acceptance standard; freeze after human calibration review.",
             "cases":cases}
    write_json(out/"annotations.json",dataset)

    # Compact visual index for reviewers; the full-resolution overlays remain
    # individually available beside each source crop.
    sheet=Image.new("RGB",(1380,1340),"#edf2f5")
    pen=ImageDraw.Draw(sheet)
    font=ImageFont.load_default(size=20)
    pen.text((20,12),"SOURCE REFERENCES / ASSISTANT DRAFT / HUMAN REVIEW PENDING",font=font,fill="#172e40")
    for ci,c in enumerate(cases):
        for vi,v in enumerate(c["views"]):
            x,y=ci*460+15,vi*640+55
            pen.text((x,y),c["id"],font=font,fill="#172e40")
            pen.text((x,y+27),v["type"],font=font,fill="#486274")
            with Image.open(out/v["source"]["reference_overlay"]) as src:
                thumb=src.copy();thumb.thumbnail((430,565))
            sheet.paste(thumb,(x+(430-thumb.width)//2,y+58))
    sheet.save(out/"reference_contact_sheet.png")

    # Synthetic controls deliberately built from printed dimension chains, not
    # from the traced reference coordinates. These do not measure agent quality.
    baseline={"schema_version":1,"kind":"synthetic_control_not_agent_output","cases":{}}
    for c in cases:
        d=c["printed_dimensions_mm"];W,L=d["plan_width"],d["plan_depth"]
        H=d.get("elevation_height",d.get("sfl_to_head_dimension"))
        objects=[box("dimensioned_envelope","module_envelope",0,0,0,W,L,H)]
        if c["variant"] in ("A","B") and c["id"].startswith("concrete"):
            windows=[(245,700),(1025,1760)] if c["variant"]=="A" else [(200,860),(1140,1660)]
            for i,(u,width) in enumerate(windows):
                objects.append(box(f"window_group_{i+1}","window_opening",W-u-width,L-20,1190,W-u,L,2815))
        else:
            for i,(x,width) in enumerate([(200,734),(1016,1594)]):
                objects.append(box(f"window_group_{i+1}","window_opening",x,L-20,1000,x+width,L,2600))
        baseline["cases"][c["id"]]={"units":"mm","objects":objects}
    controls={"nominal":baseline}
    for name in ["height_plus_20pct","width_plus_10pct","missing_windows","empty"]:
        control=copy.deepcopy(baseline);control["control"]=name
        for scene in control["cases"].values():
            if name=="empty":scene["objects"]=[]
            elif name=="missing_windows":scene["objects"]=[o for o in scene["objects"] if o["category"]!="window_opening"]
            else:
                axis,factor=(2,1.2) if name.startswith("height") else (0,1.1)
                for obj in scene["objects"]:
                    for vertex in obj["vertices"]:vertex[axis]*=factor
        controls[name]=control
    for name,control in controls.items():write_json(out/"controls"/(name+".json"),control)
    print(f"Wrote {len(cases)} cases, {sum(len(c['views']) for c in cases)} draft views: {out}")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=DEFAULT_OUT)
    build(parser.parse_args().out)
