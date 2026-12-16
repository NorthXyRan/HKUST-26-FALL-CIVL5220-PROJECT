"""Build explicit wall/slab solids and real rectangular wall apertures.

This is a schematic geometry backend, not a Revit emulator. No dimensions are
inferred here: vertical dimensions and construction assumptions are supplied in
the spec. Closed rectangular rooms become partitions; open/remainder rooms do not.
Only one unsplit rectangular module is supported in this development backend.
"""
from __future__ import annotations

import math


FACES = [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
         [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]]


def solid(ident, category, bounds, **extra):
    x0, y0, z0, x1, y1, z1 = bounds
    if not all(math.isfinite(x) for x in bounds) or min(x1-x0, y1-y0, z1-z0) <= 0:
        raise ValueError(f"invalid solid bounds: {ident}")
    return {"id": ident, "category": category, "vertices": [
        [x0,y0,z0], [x1,y0,z0], [x1,y1,z0], [x0,y1,z0],
        [x0,y0,z1], [x1,y0,z1], [x1,y1,z1], [x0,y1,z1]],
        "faces": [list(f) for f in FACES], **extra}


def _wall_box(axis, fixed, a, b, z0, z1, thickness):
    return ([a, fixed-thickness/2, z0, b, fixed+thickness/2, z1] if axis == "x"
            else [fixed-thickness/2, a, z0, fixed+thickness/2, b, z1])


def _wall(ident, axis, fixed, start, end, z0, z1, thickness, openings, category):
    """Partition a wall around apertures; no opaque solid crosses an opening."""
    for o in openings:
        if not (start <= o["start"] < o["end"] <= end and z0 <= o["bottom"] < o["top"] <= z1):
            raise ValueError(f"opening outside wall {ident}: {o['id']}")
    for i, a in enumerate(openings):
        for b in openings[i+1:]:
            if min(a["end"],b["end"]) > max(a["start"],b["start"]) and min(a["top"],b["top"]) > max(a["bottom"],b["bottom"]):
                raise ValueError(f"overlapping apertures: {a['id']}, {b['id']}")
    xs = sorted({start, end, *(x for o in openings for x in (o["start"], o["end"]))})
    zs = sorted({z0, z1, *(z for o in openings for z in (o["bottom"], o["top"]))})
    objects = []
    for a,b in zip(xs,xs[1:]):
        for lo,hi in zip(zs,zs[1:]):
            if any(o["start"] < (a+b)/2 < o["end"] and o["bottom"] < (lo+hi)/2 < o["top"] for o in openings):
                continue
            objects.append(solid(f"{ident}_{len(objects)}", category,
                                 _wall_box(axis,fixed,a,b,lo,hi,thickness), wall_id=ident))
    return objects


def build_model(snapshot, spec):
    modules = snapshot.live_modules()
    if not snapshot.ok or len(modules) != 1 or snapshot.merges or modules[0].split_from:
        raise ValueError("backend requires one valid unsplit rectangular module")
    r = modules[0].rect
    if r.x != 0 or r.y != 0:
        raise ValueError("development backend requires a local (0,0) module origin")
    w, d = r.length, r.width
    h, t, p = (spec[k] for k in ("height_mm", "wall_thickness_mm", "partition_thickness_mm"))
    floor, roof, door_h = (spec[k] for k in ("floor_thickness_mm", "roof_thickness_mm", "door_height_mm"))
    if not all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and v>0 for v in (w,d,h,t,p,floor,roof,door_h)):
        raise ValueError("all construction dimensions must be finite and positive")
    if 2*t >= min(w,d) or floor+roof+door_h > h:
        raise ValueError("construction dimensions do not fit the module")
    bounds = {"south":("x",t/2,t,w-t), "north":("x",d-t/2,t,w-t),
              "west":("y",t/2,0,d), "east":("y",w-t/2,0,d)}
    openings = []
    for o in snapshot.openings:
        if o.kind != "door":
            raise ValueError("hole semantics are not implemented by this backend")
        if o.host == modules[0].var:
            openings.append({"id":f"entry_{len(openings)}", "wall_id":o.side,
                             "start":o.start,"end":o.end,"bottom":floor,"top":floor+door_h,"kind":"door"})
    for o in spec.get("windows",[]):
        if o["side"] not in bounds:
            raise ValueError("unknown window side")
        openings.append({"id":o["id"],"wall_id":o["side"],"start":o["start_mm"],
                         "end":o["start_mm"]+o["width_mm"],"bottom":o["bottom_mm"],
                         "top":o["bottom_mm"]+o["height_mm"],"kind":"window"})
    objects = [solid("floor","floor",[0,0,0,w,d,floor]),
               solid("roof","roof",[0,0,h-roof,w,d,h])]
    for side,(axis,fixed,start,end) in bounds.items():
        os = [o for o in openings if o["wall_id"] == side]
        objects += _wall(side,axis,fixed,start,end,floor,h-roof,t,os,"exterior_wall")
    warnings = ["Interior room sizes and entry-door positions are inherited estimates, not dimensioned ground truth.",
                "Wall/slab/frame thicknesses, door heights and construction details are explicit assumptions.",
                "Architectural fin, services, fixtures and window mullions are not reconstructed."]
    # Only non-exterior room edges are built; exterior walls belong to the module.
    for room in snapshot.rooms:
        if room.open or room.kind != "rect":
            continue
        q = room.rect
        for side in ("north","south","east","west"):
            fixed,a,b = q.side(side)
            axis = "x" if side in ("north","south") else "y"
            if (axis == "x" and fixed in (0,d)) or (axis == "y" and fixed in (0,w)):
                continue
            a,b = max(a,t/2),min(b,(w if axis=="x" else d)-t/2)
            ident=f"partition_{room.var}_{side}"
            os=[]
            for o in snapshot.openings:
                if o.host==room.var and o.side==side and o.kind=="door":
                    aperture={"id":f"{ident}_door","wall_id":ident,"start":o.start,"end":o.end,
                              "bottom":floor,"top":floor+door_h,"kind":"door"}
                    os.append(aperture)
            objects += _wall(ident,axis,fixed,a,b,floor,h-roof,p,os,"partition")
            bounds[ident]=(axis,fixed,a,b)
            openings += os
    # Glazing/frame objects are generated from the SAME apertures used to cut walls.
    for o in openings:
        axis,fixed,_,_ = bounds[o["wall_id"]]
        a,b,lo,hi = (o[k] for k in ("start","end","bottom","top"))
        if o["kind"] == "door":
            objects.append(solid(o["id"]+"_leaf","door",_wall_box(axis,fixed,a+8,b-8,lo+8,hi-8,35)))
            continue
        frame=40
        if min(b-a,hi-lo) <= 2*frame:
            raise ValueError("window too small for assumed frame")
        for suffix,aa,bb,ll,hh in [("sill",a,b,lo,lo+frame),("head",a,b,hi-frame,hi),
                                  ("left",a,a+frame,lo+frame,hi-frame),("right",b-frame,b,lo+frame,hi-frame)]:
            objects.append(solid(o["id"]+"_"+suffix,"window_frame",_wall_box(axis,fixed,aa,bb,ll,hh,60)))
        objects.append(solid(o["id"]+"_glazing","glazing",_wall_box(axis,fixed,a+frame,b-frame,lo+frame,hi-frame,8)))
        # Actual aperture perimeter at the exterior wall face, for scoped line evaluation.
        outer = {"north":d,"south":0,"west":0,"east":w}[o["wall_id"]]
        o["vertices"] = ([[a,outer,lo],[b,outer,lo],[b,outer,hi],[a,outer,hi]] if axis=="x"
                         else [[outer,a,lo],[outer,b,lo],[outer,b,hi],[outer,a,hi]])
    return {"schema_version":1,"units":"mm","backend":"schematic_rectangular_solids_v1",
            "objects":objects,"openings":openings,"spec":spec,"warnings":warnings}


def evaluation_scene(model):
    """Derive scoped envelope and window-opening contours from generated geometry.

    Envelope is the built structure's bounding box, NOT a solid inserted into the
    rendered model. This deliberately measures only the pilot's limited layers.
    """
    verts=[v for o in model["objects"] if o["category"] in ("floor","roof","exterior_wall") for v in o["vertices"]]
    if not verts:
        return {"units":"mm","objects":[]}
    lo=[min(v[i] for v in verts) for i in range(3)]
    hi=[max(v[i] for v in verts) for i in range(3)]
    objects=[solid("derived_structural_bounds","module_envelope",lo+hi)]
    for o in model["openings"]:
        if o["kind"]=="window":
            objects.append({"id":o["id"],"category":"window_opening","vertices":o["vertices"],
                            "faces":[[0,1,2],[0,2,3]]})
    return {"units":"mm","objects":objects}
