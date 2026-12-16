"""Two explicit, source-reviewed geometry revisions; no optimization against scores."""
from __future__ import annotations

from copy import deepcopy
import math

from .builder import _wall, _wall_box, solid


def _leaf_between(ident, start, end, bottom, top, thickness=30):
    """A physical rectangular leaf, oriented along a source-reviewed plan segment."""
    ax,ay=start;bx,by=end
    length=math.hypot(bx-ax,by-ay)
    if length<=0:raise ValueError("door leaf segment must have positive length")
    obj=solid(ident,"door",[0,-thickness/2,bottom,length,thickness/2,top])
    ux,uy=(bx-ax)/length,(by-ay)/length
    obj["vertices"]=[[ax+x*ux-y*uy,ay+x*uy+y*ux,z] for x,y,z in obj["vertices"]]
    return obj


def refine_plan(previous, reading, case_id):
    model=deepcopy(previous)
    recipe=reading["round_2"];c=recipe["cases"][case_id]
    t=c["wall_thickness_mm"]
    floor=next(o for o in model["objects"] if o["category"]=="floor")
    w=max(v[0] for v in floor["vertices"]);d=max(v[1] for v in floor["vertices"])
    lo=max(v[2] for v in floor["vertices"])
    hi=min(v[2] for o in model["objects"] if o["category"]=="roof" for v in o["vertices"])
    door_top=lo+model["spec"]["door_height_mm"]
    model["objects"]=[o for o in model["objects"] if o["category"] not in ("exterior_wall","partition","door")]
    north_shift=(model["spec"]["wall_thickness_mm"]-t["north"])/2
    for o in model["objects"]:
        if o["category"] in ("window_frame","glazing"):
            o["vertices"]=[[x,y+north_shift,z] for x,y,z in o["vertices"]]
    windows=[o for o in model["openings"] if o["kind"]=="window"]
    entry={"id":"entry","kind":"door","wall_id":"south","start":recipe["door_start_mm"],
           "end":recipe["door_start_mm"]+recipe["door_width_mm"],"bottom":lo,"top":door_top}
    sides={"south":("x",t["south"]/2,t["west"],w-t["east"]),
           "north":("x",d-t["north"]/2,t["west"],w-t["east"]),
           "west":("y",t["west"]/2,0,d),"east":("y",w-t["east"]/2,0,d)}
    for side,(axis,fixed,a,b) in sides.items():
        openings=windows if side=="north" else ([entry] if side=="south" else [])
        model["objects"] += _wall(side,axis,fixed,a,b,lo,hi,t[side],openings,"exterior_wall")
    left=c["wet_partition_left_mm"];thick=c["wet_partition_thickness_mm"]
    bottom=c["wet_partition_bottom_mm"];door_y=c["wet_door_wall_y_mm"];vest=c["vestibule_wall_y_mm"]
    model["objects"] += _wall("wet_west","y",left+thick/2,bottom,d-t["north"],lo,hi,thick,[],"partition")
    # Source wet door retains short nibs, with the folding leaves open to the north.
    wet_door={"id":"wet_door","kind":"door","wall_id":"wet_south","start":left+thick+60,
              "end":w-t["east"]-120,"bottom":lo,"top":door_top}
    model["objects"] += _wall("wet_south","x",door_y,left+thick,w-t["east"],lo,hi,thick,[wet_door],"partition")
    model["objects"] += _wall("vestibule_south","x",vest,left,w-t["east"],lo,hi,thick,[],"partition")
    model["objects"] += _wall("vestibule_return","y",left+thick/2,vest,vest+100,lo,hi,thick,[],"partition")
    # Door geometry changes, rather than adding 2D swing symbols to the projection.
    hinge=(entry["start"]+20,t["south"])
    model["objects"].append(_leaf_between("entry_open_leaf",hinge,(hinge[0],hinge[1]+recipe["door_width_mm"]-20),lo+8,door_top-8,40))
    hinge=(wet_door["start"],door_y)
    fold=(hinge[0]+70,door_y+310)
    model["objects"].append(_leaf_between("wet_fold_leaf_1",hinge,fold,lo+8,door_top-8,25))
    model["objects"].append(_leaf_between("wet_fold_leaf_2",fold,(hinge[0]+190,door_y),lo+8,door_top-8,25))
    model["openings"]=windows+[entry,wet_door]
    model["spec"]["plan_refinement"]=deepcopy(c)
    model["revision"]={"round":2,"basis":recipe["source_basis"],"changes":recipe["changes"]}
    model["warnings"]=reading["still_unresolved"]
    return model


def refine_facade(previous, reading, case_id):
    model=deepcopy(previous);r=reading["round_3"]
    t=model["spec"]["plan_refinement"]["wall_thickness_mm"]["north"]
    floor=next(o for o in model["objects"] if o["category"]=="floor")
    w=max(v[0] for v in floor["vertices"]);d=max(v[1] for v in floor["vertices"])
    h=max(v[2] for o in model["objects"] for v in o["vertices"])
    fixed=d-t/2;bar=r["mullion_thickness_mm"];transom=r["transom_z_mm"]
    for window in [o for o in model["openings"] if o["kind"]=="window"]:
        a,b,lo,hi=(window[k] for k in ("start","end","bottom","top"))
        large=(b-a)>1000;lower_count=4 if large else 2;upper_count=2 if large else 1
        def add(name,x0,x1,z0,z1,depth=60):
            model["objects"].append(solid(window["id"]+"_"+name,"window_frame",_wall_box("x",fixed,x0,x1,z0,z1,depth)))
        add("transom",a+40,b-40,transom-bar/2,transom+bar/2)
        for band,z0,z1,count in [("lower",lo+40,transom-bar/2,lower_count),("upper",transom+bar/2,hi-40,upper_count)]:
            width=(b-a-80)/count
            for i in range(1,count):
                x=a+40+width*i
                add(f"{band}_mullion_{i}",x-bar/2,x+bar/2,z0,z1)
            # Separate physical sash rims reveal each casement pane in elevation.
            for i in range(count):
                x0=a+40+width*i+10;x1=a+40+width*(i+1)-10
                zz0=z0+12;zz1=z1-12;f=r["sash_frame_mm"]
                for name,aa,bb,ll,hh in [("bottom",x0,x1,zz0,zz0+f),("top",x0,x1,zz1-f,zz1),
                                          ("left",x0,x0+f,zz0+f,zz1-f),("right",x1-f,x1,zz0+f,zz1-f)]:
                    add(f"{band}_sash_{i}_{name}",aa,bb,ll,hh,45)
    if case_id.endswith("_A"):
        model["objects"].append(solid("architectural_fin","exterior_wall",
                                     [w-r["fin_width_mm"],d,0,w,d+r["fin_projection_mm"],h],wall_id="fin"))
    model["spec"]["facade_refinement"]=deepcopy(r)
    model["revision"]={"round":3,"basis":r["evidence"],"changes":r["changes"]}
    model["warnings"]=reading["still_unresolved"]
    return model
