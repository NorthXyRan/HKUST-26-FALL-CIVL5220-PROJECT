"""Raster drawings from physical triangle meshes, with frozen PDF view calibration.

Plan: actual horizontal mesh/plane intersection, with adjoining solids unioned.
Elevation: orthographic triangle z-buffer, followed by visible category/depth edges.
This optional drawing backend uses numpy and Pillow (the pipeline dependency group).
It never reads model specs, aperture metadata, bounding boxes or reference annotations.
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np
from PIL import Image, ImageDraw

from framework.reprojection import project_scene
from framework.reprojection.geometry import view_frame


GROUPS={"exterior_wall":1,"partition":1,"floor":1,"roof":1,
        "door":2,"window_frame":3,"glazing":4,"ceramic":5,"seat":6,"metal":7,
        "dark_metal":8,"countertop":9,"cabinet":10,"hob":11}


def boundary(mask):
    """One-pixel inside boundary, without wraparound at canvas borders."""
    p=np.pad(mask,1,constant_values=False)
    inside=p[1:-1,1:-1] & p[:-2,1:-1] & p[2:,1:-1] & p[1:-1,:-2] & p[1:-1,2:]
    return mask & ~inside


def _loops(lines):
    # Triangle/plane segments can be split at face diagonals; stitch every segment.
    edges=set()
    for line in lines:
        a,b=(tuple(round(x,5) for x in p) for p in line["points_mm"])
        if a!=b:edges.add(tuple(sorted((a,b))))
    neighbors=defaultdict(set)
    for a,b in edges:neighbors[a].add(b);neighbors[b].add(a)
    if any(len(v)!=2 for v in neighbors.values()):
        raise ValueError("section is not closed loops; supply closed manifold component meshes")
    loops=[]
    while edges:
        a,b=next(iter(edges));edges.remove(tuple(sorted((a,b))))
        loop=[a,b]
        while loop[-1]!=loop[0]:
            current=loop[-1]
            nxt=next((v for v in neighbors[current] if tuple(sorted((current,v))) in edges),None)
            if nxt is None:raise ValueError("open section contour")
            edges.remove(tuple(sorted((current,nxt))))
            loop.append(nxt)
        loops.append(loop[:-1])
    return loops


def section_drawing(model, view, cut_height_mm=1290, *, return_occupancy=False):
    """Return the real plan section through component solids, not a top-down box."""
    if view["frame"]["normal"]!=[0,0,1]:
        raise ValueError("plan section requires a +Z view normal")
    width,height=view["source"]["image_size_px"]
    ox,oy=view["calibration"]["image_origin_px"]
    scale=view["calibration"]["image_px_per_mm"]
    section_view={**view,"projection":{"mode":"section","plane_offset_mm":cut_height_mm-view["frame"]["origin_mm"][2]}}
    layers={}
    for obj in model["objects"]:
        group=GROUPS.get(obj["category"],5)
        lines=project_scene({"units":"mm","objects":[obj]},section_view)
        if not lines:continue
        mask=np.zeros((height,width),dtype=bool)
        for loop in _loops(lines):
            canvas=Image.new("1",(width,height))
            ImageDraw.Draw(canvas).polygon([(ox+x*scale,oy-y*scale) for x,y in loop],fill=1)
            # Even/odd fill preserves holes in section contours.
            mask ^= np.array(canvas,dtype=bool)
        if group not in layers:layers[group]=mask
        else:layers[group] |= mask
    ink=np.zeros((height,width),dtype=bool)
    for mask in layers.values():ink |= boundary(mask)
    if return_occupancy:
        occupied=np.zeros_like(ink)
        for mask in layers.values():occupied |= mask
        return ink,occupied
    return ink


def architectural_plan(model,view,cut_height_mm=1290):
    """Cut boundaries plus visible below-cut fixture surfaces, from real geometry.

    The current backend includes components wholly below the cut (all supplied
    fixtures). Structural cut occupancy occludes them. This doesn't infer symbol
    arcs, dashed overhead objects, or missing fixtures from source drawings.
    """
    section,occupied=section_drawing(model,view,cut_height_mm,return_occupancy=True)
    below={"units":"mm","objects":[o for o in model["objects"]
        if o["category"] not in ("floor","roof") and max(v[2] for v in o["vertices"])<cut_height_mm-1e-6]}
    # Higher discontinuity threshold avoids turning sloping bowls into contour shading.
    visible=elevation_drawing(below,view,depth_jump_mm=60,detect_creases=True)
    return section | (visible & ~occupied)


def elevation_drawing(model, view, depth_jump_mm=10, *, detect_creases=False):
    """Opaque visible-surface line drawing from all actual triangles; no hidden edges."""
    origin,u,v,normal,_,_=view_frame(view)
    width,height=view["source"]["image_size_px"]
    ox,oy=view["calibration"]["image_origin_px"]
    scale=view["calibration"]["image_px_per_mm"]
    depth=np.full((height,width),-np.inf)
    labels=np.zeros((height,width),dtype=np.uint8)
    normals=np.zeros((height,width,3)) if detect_creases else None
    for obj in model["objects"]:
        verts=np.asarray(obj["vertices"],dtype=float)-origin
        xx=ox+(verts @ u)*scale; yy=oy-(verts @ v)*scale; zz=verts @ normal
        for face in obj["faces"]:
            px=xx[face];py=yy[face];pz=zz[face]
            den=(py[1]-py[2])*(px[0]-px[2])+(px[2]-px[1])*(py[0]-py[2])
            if abs(den)<1e-10:continue
            x0=max(0,int(np.floor(px.min())));x1=min(width-1,int(np.ceil(px.max())))
            y0=max(0,int(np.floor(py.min())));y1=min(height-1,int(np.ceil(py.max())))
            if x1<x0 or y1<y0:continue
            y,x=np.mgrid[y0:y1+1,x0:x1+1];x=x+0.5;y=y+0.5
            a=((py[1]-py[2])*(x-px[2])+(px[2]-px[1])*(y-py[2]))/den
            b=((py[2]-py[0])*(x-px[2])+(px[0]-px[2])*(y-py[2]))/den
            c=1-a-b
            z=a*pz[0]+b*pz[1]+c*pz[2]
            patch=depth[y0:y1+1,x0:x1+1]
            visible=(a>=-1e-8)&(b>=-1e-8)&(c>=-1e-8)&(z>patch+1e-6)
            patch[visible]=z[visible]
            labels[y0:y1+1,x0:x1+1][visible]=GROUPS.get(obj["category"],5)
            if detect_creases:
                tri=verts[face];normal_3d=np.cross(tri[1]-tri[0],tri[2]-tri[0])
                normal_3d/=np.linalg.norm(normal_3d)
                normals[y0:y1+1,x0:x1+1][visible]=normal_3d
    ink=np.zeros((height,width),dtype=bool)
    for group in np.unique(labels):
        if group:ink |= boundary(labels==group)
    # Recess edges can have the same category on both sides.
    for axis in (0,1):
        a=[slice(None),slice(None)];b=list(a)
        a[axis]=slice(1,None);b[axis]=slice(None,-1)
        a,b=tuple(a),tuple(b)
        good=(labels[a]>0)&(labels[b]>0)
        delta=np.zeros_like(depth[a]);np.subtract(depth[a],depth[b],out=delta,where=good)
        ink[a] |= good & (np.abs(delta)>depth_jump_mm)
        if detect_creases:
            # Visible surface bends >45 degrees, e.g. ceramic basin rim/cavity.
            ink[a] |= good & (np.sum(normals[a]*normals[b],axis=2)<0.7071)
    return ink


def expand_disk(mask, radius_px):
    out=np.zeros_like(mask)
    radius=int(np.floor(radius_px));h,w=mask.shape
    for dy in range(-radius,radius+1):
        for dx in range(-radius,radius+1):
            if dx*dx+dy*dy>radius_px*radius_px:continue
            sy0=max(0,-dy);sy1=min(h,h-dy);sx0=max(0,-dx);sx1=min(w,w-dx)
            out[sy0+dy:sy1+dy,sx0+dx:sx1+dx] |= mask[sy0:sy1,sx0:sx1]
    return out


def compare_ink(predicted, reference, valid, tolerance_px):
    """Pixel diagnostic against raw PDF ink; fixtures and drawing symbols remain."""
    pred=predicted & valid;ref=reference & valid
    matched_pred=pred & expand_disk(ref,tolerance_px)
    matched_ref=ref & expand_disk(pred,tolerance_px)
    precision=float(matched_pred.sum()/pred.sum()) if pred.any() else 0.0
    recall=float(matched_ref.sum()/ref.sum()) if ref.any() else 0.0
    f1=2*precision*recall/(precision+recall) if precision+recall else 0.0
    return {"precision":precision,"recall":recall,"f1":f1,"predicted_pixels":int(pred.sum()),
            "reference_pixels":int(ref.sum()),"tolerance_px":float(tolerance_px)},matched_pred,matched_ref
