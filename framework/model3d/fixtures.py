"""Source-placed physical sanitary and kitchen meshes, with real bowl cavities.

Footprints are saved visual estimates. All geometry is explicit mm triangles;
no 2D fixture symbols are inserted into drawings or used as score substitutes.
"""
from __future__ import annotations

from copy import deepcopy
import math

from .builder import solid


def ellipse(cx,cy,rx,ry,n=48,power=2):
    if min(rx,ry)<=0 or n<8:raise ValueError("invalid rounded profile")
    points=[]
    for i in range(n):
        a=2*math.pi*i/n
        c,s=math.cos(a),math.sin(a)
        points.append([cx+rx*math.copysign(abs(c)**(2/power),c),cy+ry*math.copysign(abs(s)**(2/power),s)])
    return points


def loft(ident,category,rings,cap_bottom=True,cap_top=True,**extra):
    """Closed outward-to-inward profile; descending inner rings form a cavity."""
    n=len(rings[0][0])
    if any(len(points)!=n for points,_ in rings):raise ValueError("profile point counts must match")
    verts=[[x,y,z] for points,z in rings for x,y in points];faces=[]
    for j in range(len(rings)-1):
        for i in range(n):
            k=(i+1)%n;a=j*n+i;b=j*n+k;c=(j+1)*n+k;d=(j+1)*n+i
            faces += [[a,b,c],[a,c,d]]
    if cap_bottom:
        for i in range(1,n-1):faces.append([0,i+1,i])
    if cap_top:
        a=(len(rings)-1)*n
        for i in range(1,n-1):faces.append([a,a+i,a+i+1])
    return {"id":ident,"category":category,"vertices":verts,"faces":faces,**extra}


def _bbox(c,key):
    x0,y0,x1,y1=c[key];ox,oy=c["origin_px"];s=c["px_per_mm"]
    return [(x0-ox)/s,(oy-y1)/s,(x1-ox)/s,(oy-y0)/s]


def _profile(bounds,scale=1,power=3):
    x0,y0,x1,y1=bounds
    return ellipse((x0+x1)/2,(y0+y1)/2,(x1-x0)*scale/2,(y1-y0)*scale/2,power=power)


def _pipe(ident,points,radius=10,category="metal"):
    """Tubular tap with a vertical stem and bent horizontal spout."""
    # Each segment is a separate capped, manifold physical component.
    result=[]
    for j,(a,b) in enumerate(zip(points,points[1:])):
        axis=[b[k]-a[k] for k in range(3)];length=math.sqrt(sum(x*x for x in axis));axis=[x/length for x in axis]
        ref=[0,0,1] if abs(axis[2])<0.9 else [0,1,0]
        u=[axis[1]*ref[2]-axis[2]*ref[1],axis[2]*ref[0]-axis[0]*ref[2],axis[0]*ref[1]-axis[1]*ref[0]]
        ul=math.sqrt(sum(x*x for x in u));u=[x/ul for x in u]
        v=[axis[1]*u[2]-axis[2]*u[1],axis[2]*u[0]-axis[0]*u[2],axis[0]*u[1]-axis[1]*u[0]]
        rings=[]
        for center in (a,b):
            rings.append([[center[k]+radius*(math.cos(t)*u[k]+math.sin(t)*v[k]) for k in range(3)] for t in [2*math.pi*i/16 for i in range(16)]])
        verts=rings[0]+rings[1];faces=[]
        for i in range(16):
            q=(i+1)%16;faces += [[i,q,16+q],[i,16+q,16+i]]
        for i in range(1,15):faces += [[0,i+1,i],[16,16+i,16+i+1]]
        result.append({"id":f"{ident}_{j}","category":category,"vertices":verts,"faces":faces})
    return result


def _floor_height(model):
    return max(v[2] for o in model["objects"] if o["category"]=="floor" for v in o["vertices"])


def add_sanitary(previous,reading,case_id):
    model=deepcopy(previous);c=reading["cases"][case_id];r=reading["round_4"];z=_floor_height(model)
    bowl=_bbox(c,"bowl_bbox_px");tank=_bbox(c,"cistern_bbox_px");basin=_bbox(c,"basin_bbox_px")
    objects=model["objects"]
    objects.append(loft("toilet_pedestal","ceramic",[(_profile(bowl,.52),z),(_profile(bowl,.56),z+230)]))
    seat_z=z+r["toilet_seat_above_floor_mm"]
    objects.append(loft("toilet_bowl","ceramic",[(_profile(bowl,.55),z+180),(_profile(bowl,.85),seat_z-70),
        (_profile(bowl,1),seat_z-25),(_profile(bowl,.76),seat_z-25),(_profile(bowl,.38),seat_z-190)]))
    objects.append(loft("toilet_seat","seat",[(_profile(bowl,1.03),seat_z-25),(_profile(bowl,1.03),seat_z),
        (_profile(bowl,.73),seat_z),(_profile(bowl,.73),seat_z-25),(_profile(bowl,1.03),seat_z-25)],False,False))
    # Weld the closing profile to avoid an open ring seam.
    _weld_closing_ring(objects[-1],48)
    objects.append(loft("toilet_cistern","ceramic",[(_profile(tank,.96,power=6),z+330),(_profile(tank,1,power=6),z+r["cistern_top_above_floor_mm"])]))
    tx=(tank[0]+tank[2])/2;ty=(tank[1]+tank[3])/2
    objects.append(loft("toilet_flush_button","metal",[(ellipse(tx,ty,14,14),z+r["cistern_top_above_floor_mm"]),
                                                             (ellipse(tx,ty,14,14),z+r["cistern_top_above_floor_mm"]+5)]))
    rim=z+r["basin_rim_above_floor_mm"]
    objects.append(loft("washbasin_pedestal","ceramic",[(_profile(basin,.28),z),(_profile(basin,.34),rim-140)]))
    objects.append(loft("washbasin","ceramic",[(_profile(basin,.48),rim-160),(_profile(basin,1),rim),
        (_profile(basin,.79),rim),(_profile(basin,.56),rim-120)]))
    bx=(basin[0]+basin[2])/2;by=(basin[1]+basin[3])/2
    objects.append(loft("washbasin_drain","metal",[(ellipse(bx,by,12,12),rim-118),(ellipse(bx,by,12,12),rim-115)]))
    tap_y=basin[1]+20
    objects += _pipe("washbasin_tap",[(bx,tap_y,rim-5),(bx,tap_y,rim+125),(bx,by,rim+125),(bx,by,rim+90)],10)
    model["revision"]={"round":4,"changes":r["changes"],"basis":reading["basis"]}
    model["spec"]["fixture_reading"]={"case":deepcopy(c),"sanitary":deepcopy(r)}
    model["warnings"]=reading["unresolved"]
    return model


def _weld_closing_ring(obj,n):
    last=len(obj["vertices"])-n
    obj["faces"]=[[i-last if i>=last else i for i in face] for face in obj["faces"]]
    obj["vertices"]=obj["vertices"][:last]


def add_kitchen(previous,reading,case_id):
    model=deepcopy(previous);c=reading["cases"][case_id];r=reading["round_5"];z=_floor_height(model)
    ox,oy=c["origin_px"];s=c["px_per_mm"]
    polygon=[[(x-ox)/s,(oy-y)/s] for x,y in c["counter_vertices_px"]]
    x0=min(p[0] for p in polygon);x1=max(p[0] for p in polygon)
    y0=min(p[1] for p in polygon);y1=max(p[1] for p in polygon)
    elbow_x=polygon[3][0];elbow_y=polygon[3][1]
    sink=_bbox(c,"sink_bbox_px");hob=_bbox(c,"hob_bbox_px")
    top=z+r["counter_above_floor_mm"];thick=r["counter_thickness_mm"]
    # Grid cells physically remove the sink opening from the L-shaped counter.
    xs=sorted({x0,elbow_x,x1,sink[0],sink[2]});ys=sorted({y0,elbow_y,y1,sink[1],sink[3]})
    n=0
    for a,b in zip(xs,xs[1:]):
        for lo,hi in zip(ys,ys[1:]):
            mx,my=(a+b)/2,(lo+hi)/2
            if mx>elbow_x and my<elbow_y:continue
            if sink[0]<mx<sink[2] and sink[1]<my<sink[3]:continue
            model["objects"].append(solid(f"countertop_{n}","countertop",[a,lo,top-thick,b,hi,top]));n+=1
    # Cabinet panels and solid sides leave the sink cavity unobstructed.
    model["objects"] += [solid("kitchen_west_base","cabinet",[x0,y0,z+80,elbow_x,y1,top-thick]),
                          solid("kitchen_north_cabinet_back","cabinet",[elbow_x,y1-25,z+80,x1,y1,top-thick]),
                          solid("kitchen_north_cabinet_front","cabinet",[elbow_x,elbow_y,z+80,x1,elbow_y+25,top-thick]),
                          solid("kitchen_north_cabinet_end","cabinet",[x1-25,elbow_y,z+80,x1,y1,top-thick])]
    sx=(sink[0]+sink[2])/2;sy=(sink[1]+sink[3])/2;depth=r["sink_depth_mm"]
    model["objects"].append(loft("kitchen_sink","metal",[(_profile(sink,.78,power=10),top-depth-10),
        (_profile(sink,1,power=12),top+5),(_profile(sink,.85,power=12),top+5),(_profile(sink,.70,power=8),top-depth)]))
    model["objects"].append(loft("kitchen_sink_drain","dark_metal",[(ellipse(sx,sy,13,13),top-depth+2),(ellipse(sx,sy,13,13),top-depth+5)]))
    tap_x=sink[0]+25;tap_y=sink[3]+40
    model["objects"] += _pipe("kitchen_tap",[(tap_x,tap_y,top),(tap_x,tap_y,top+220),
                                              (sx,sy,top+220),(sx,sy,top+175)],12)
    model["objects"].append(solid("hob","hob",[hob[0],hob[1],top,hob[2],hob[3],top+15]))
    hx=(hob[0]+hob[2])/2-30;hy=(hob[1]+hob[3])/2;rad=min(hob[2]-hob[0],hob[3]-hob[1])*.30
    ring=loft("hob_burner_ring","dark_metal",[(ellipse(hx,hy,rad,rad),top+15),(ellipse(hx,hy,rad,rad),top+30),
        (ellipse(hx,hy,rad-15,rad-15),top+30),(ellipse(hx,hy,rad-15,rad-15),top+15),(ellipse(hx,hy,rad,rad),top+15)],False,False)
    _weld_closing_ring(ring,48);model["objects"].append(ring)
    model["objects"].append(loft("hob_control","metal",[(ellipse(hob[2]-25,hy,10,10),top+15),(ellipse(hob[2]-25,hy,10,10),top+30)]))
    model["revision"]={"round":5,"changes":r["changes"],"basis":reading["basis"]}
    model["spec"]["fixture_reading"]["kitchen"]=deepcopy(r)
    model["warnings"]=reading["unresolved"]
    return model
