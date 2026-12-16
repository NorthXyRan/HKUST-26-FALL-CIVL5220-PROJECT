"""Project IFC solids into vector floor plans in the project coordinate system."""
import math, re
import numpy as np
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.units import mm
import ifcopenshell as I
import ifcopenshell.geom as G
from ifcopenshell.util import element as E, placement as P, unit as U
import shapely
from shapely.geometry import Polygon, box, LineString
from shapely.ops import unary_union, polygonize
MODELS = ['BIM_meeting_room', 'BIM_residential_building', 'rac_advanced_sample_project']

def rgb(h):
    return HexColor(h)

def path_poly(c, geom, tx, ty, scale, fill, stroke, lw=0.3):
    if geom is None or geom.is_empty:
        return
    if geom.geom_type == 'Polygon':
        polys = [geom]
    elif geom.geom_type == 'MultiPolygon':
        polys = geom.geoms
    else:
        for g in getattr(geom, 'geoms', []):
            path_poly(c, g, tx, ty, scale, fill, stroke, lw)
        return
    c.setLineWidth(lw)
    c.setStrokeColor(rgb(stroke))
    c.setFillColor(rgb(fill))
    for g in polys:
        p = c.beginPath()
        for ring in [g.exterior] + list(g.interiors):
            pts = list(ring.coords)
            p.moveTo(tx + pts[0][0] * scale, ty + pts[0][1] * scale)
            for x, y in pts[1:]:
                p.lineTo(tx + x * scale, ty + y * scale)
            p.close()
        c.drawPath(p, stroke=1, fill=1, fillMode=0)

def polys(g):
    if g is None or g.is_empty:
        return []
    if g.geom_type == 'Polygon':
        return [g]
    return [p for sub in getattr(g, 'geoms', []) for p in polys(sub)]

def union(ps):
    ps = [p for p in ps if p is not None and (not p.is_empty)]
    if not ps:
        return Polygon()
    try:
        return shapely.union_all(ps)
    except Exception:
        return unary_union([shapely.make_valid(p) for p in ps])

def project(v, faces, cut):
    """Clip the solid at the plan height and close section rings before projecting."""
    tri = v[faces]
    d1 = tri[:, 1, :2] - tri[:, 0, :2]
    d2 = tri[:, 2, :2] - tri[:, 0, :2]
    signed = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    upper = tri[signed > 1e-10]
    if not len(upper):
        upper = tri[signed < -1e-10]
    below = upper[upper[:, :, 2].max(1) <= cut + 1e-07] if len(upper) else np.empty((0, 3, 3))
    pieces = []
    if len(below):
        pp = shapely.polygons(below[:, :, :2])
        good = (shapely.area(pp) > 1e-09) & shapely.is_valid(pp)
        pieces.extend(pp[good])
    crossing = tri[(tri[:, :, 2].min(1) < cut - 1e-07) & (tri[:, :, 2].max(1) > cut + 1e-07)]
    lines = []
    for t in crossing:
        cross = []
        clipped = []
        dd1 = t[1, :2] - t[0, :2]
        dd2 = t[2, :2] - t[0, :2]
        up = dd1[0] * dd2[1] - dd1[1] * dd2[0] > 1e-10
        for a, b in zip(t, np.roll(t, -1, axis=0)):
            ia = a[2] <= cut
            ib = b[2] <= cut
            if ia:
                clipped.append(a[:2])
            if ia != ib:
                p = (a + (cut - a[2]) / (b[2] - a[2]) * (b - a))[:2]
                clipped.append(p)
                cross.append(tuple(np.round(p, 6)))
        if up and len(clipped) >= 3:
            p = Polygon(clipped)
            if p.is_valid and p.area > 1e-09:
                pieces.append(p)
        if len(set(cross)) == 2:
            lines.append(LineString(cross))
    cells = list(polygonize(union(lines))) if lines else []
    if len(cells) > 1:
        rings = [Polygon(p.exterior) for p in cells]
        sections = [p for p in cells if sum((r.contains(p.representative_point()) for r in rings)) % 2]
    else:
        sections = cells
    cap = union(sections)
    if not cap.is_empty and pieces:
        pp = np.array(pieces, dtype=object)
        pieces = list(pp[~shapely.covered_by(pp, cap)])
    pieces += sections
    if not pieces:
        projected = Polygon()
    elif len(pieces) > 256:
        coords = shapely.get_coordinates(np.array(pieces, dtype=object))
        coords = np.unique(np.round(coords, 6), axis=0)
        projected = shapely.concave_hull(shapely.MultiPoint(coords), ratio=0.04, allow_holes=True)
        if projected.geom_type not in ['Polygon', 'MultiPolygon']:
            projected = Polygon()
    else:
        try:
            projected = shapely.coverage_union_all(pieces)
            if not projected.is_valid:
                projected = union(pieces)
        except Exception:
            projected = union(pieces)
    return (projected.simplify(0.004, preserve_topology=True), lines, sections)

def figure(identifier, items, output, mendeley=False):
    """Use metric scale and keep the longer side within 400 mm, including margins."""
    bounds = [p.bounds for cls, p, ls, areas in items if not p.is_empty]
    if not bounds:
        points = [xy for cls, p, ls, areas in items for l in ls for xy in l.coords]
        if not points:
            return None
        a = np.array(points)
        x0, y0 = a.min(0)
        x1, y1 = a.max(0)
    else:
        x0 = min((b[0] for b in bounds))
        y0 = min((b[1] for b in bounds))
        x1 = max((b[2] for b in bounds))
        y1 = max((b[3] for b in bounds))
    scale = min(10 * mm, 390 * mm / max(x1 - x0, y1 - y0, 0.01))
    margin = 5 * mm
    w = max(20 * mm, (x1 - x0) * scale + 2 * margin)
    h = max(20 * mm, (y1 - y0) * scale + 2 * margin)
    tx = margin - x0 * scale
    ty = margin - y0 * scale
    path = output / (identifier + '.pdf')
    c = canvas.Canvas(str(path), pagesize=(w, h))
    c.setTitle(identifier + ' figure only')
    c.setAuthor('GNI BIM Dataset - Wang, Fuchs, Wu, Esser, Wrabel and Borrmann (2026), CC BY 4.0')
    c.setSubject('https://zenodo.org/records/19722012 - derived floor view, visible annotations omitted')
    if mendeley:
        c.setAuthor('Zhengtao Wang (2025), CC BY 4.0')
        c.setSubject('Mendeley Data, DOI 10.17632/fm9myphk9g.1, derived floor plan')
    for cls, p, ls, areas in items:
        if cls in ['IfcSlab', 'IfcRoof', 'IfcCovering']:
            path_poly(c, p, tx, ty, scale, '#F2F4F4', '#B8C2C7', 0.3)
    for cls, p, ls, areas in items:
        if cls in ['IfcSlab', 'IfcRoof', 'IfcCovering']:
            continue
        fill, stroke = ('#E7EEF0', '#7F939B') if cls in ['IfcPlate', 'IfcCurtainWall', 'IfcWindow'] else ('#F6F6F5', '#98A3A7')
        if cls in ['IfcWall', 'IfcWallStandardCase', 'IfcColumn', 'IfcBeam', 'IfcMember']:
            fill, stroke = ('#E0E5E6', '#78888F')
        path_poly(c, p, tx, ty, scale, fill, stroke, 0.28)
    for cls, p, ls, areas in items:
        for a in areas:
            path_poly(c, a, tx, ty, scale, '#CED9DD', '#19364A', 0.5)
        c.setStrokeColor(HexColor('#19364A'))
        c.setLineWidth(0.5)
        for line in ls:
            pts = list(line.coords)
            for a, b in zip(pts, pts[1:]):
                c.line(tx + a[0] * scale, ty + a[1] * scale, tx + b[0] * scale, ty + b[1] * scale)
    c.save()
    return path

def process(path, base, output_dir):
    if base == 0:
        return first_gni_model(path, output_dir)
    """Render one GNI file, keeping the original storey indices even for skipped levels."""
    case = f'MBL{base}'
    print('OPEN', case, path, flush=True)
    f = I.open(path)
    scale = U.calculate_unit_scale(f)
    storeys = f.by_type('IfcBuildingStorey')
    records_by_storey = {s.GlobalId: {'entity': s, 'name': s.Name or s.LongName or s.GlobalId, 'elevation': float(P.get_local_placement(s.ObjectPlacement)[2, 3] * scale) if s.ObjectPlacement else float((s.Elevation or 0) * scale), 'meshes': []} for s in storeys}
    products = [x for x in f.by_type('IfcProduct') if x.Representation and (x.is_a('IfcElement') or x.is_a('IfcSpace'))]
    products = [x for x in products if not (x.is_a('IfcBuildingElementProxy') and any((t in (x.Name or '').lower() for t in ['toposolid', 'topography', 'terrain', 'site surface'])))]
    sett = G.settings()
    sett.set(sett.USE_WORLD_COORDS, True)
    sett.set('disable-opening-subtractions', True)
    sett.set('mesher-linear-deflection', 0.01)
    sett.set('mesher-angular-deflection', 0.5)
    it = G.iterator(sett, f, 2, include=products, geometry_library='hybrid-cgal-simple-opencascade')
    all_mesh = []
    seen = set()
    if it.initialize():
        while True:
            sh = it.get()
            p = f.by_id(sh.id)
            v = np.array(sh.geometry.verts, dtype=float).reshape((-1, 3))
            faces = np.array(sh.geometry.faces, dtype=np.int32).reshape((-1, 3))
            if len(v) and len(faces) and np.isfinite(v).all():
                container = E.get_container(p)
                if p.is_a('IfcSpace'):
                    container = E.get_aggregate(p)
                while container and (not container.is_a('IfcBuildingStorey')):
                    container = E.get_aggregate(container)
                sg = container.GlobalId if container else None
                m = {'guid': p.GlobalId, 'class': p.is_a(), 'name': getattr(p, 'LongName', None) or p.Name or p.is_a(), 'v': v, 'f': faces, 'sg': sg}
                if p.is_a('IfcOpeningElement'):
                    rels = getattr(p, 'VoidsElements', [])
                    m['host'] = rels[0].RelatingBuildingElement.GlobalId if rels else None
                all_mesh.append(m)
                seen.add(p.GlobalId)
                if sg in records_by_storey:
                    records_by_storey[sg]['meshes'].append(m)
            if not it.next():
                break
    if not all_mesh:
        raise RuntimeError('No renderable physical geometry')
    skipped = len([p for p in products if p.GlobalId not in seen])
    print('MESHED', case, len(all_mesh), 'missing', skipped, flush=True)
    votes = []
    for m in all_mesh:
        if m['class'] not in ['IfcWall', 'IfcWallStandardCase']:
            continue
        hull = shapely.MultiPoint(m['v'][:, :2]).minimum_rotated_rectangle
        if hull.geom_type != 'Polygon':
            continue
        xy = np.array(hull.exterior.coords)
        ds = np.diff(xy, axis=0)
        ls = np.linalg.norm(ds, axis=1)
        j = int(np.argmax(ls))
        if ls[j] > 0.8:
            votes.append((math.atan2(ds[j, 1], ds[j, 0]) % (math.pi / 2), float(ls[j])))
    angle = 0
    if votes:
        bins = {}
        for a, w in votes:
            bins[round(math.degrees(a))] = bins.get(round(math.degrees(a)), 0) + w
        centre = math.radians(max(bins, key=bins.get))
        near = [(a, w) for a, w in votes if abs(math.sin(2 * (a - centre))) < 0.08]
        if near:
            angle = math.atan2(sum((math.sin(4 * a) * w for a, w in near)), sum((math.cos(4 * a) * w for a, w in near))) / 4
    rot = np.array([[math.cos(angle), math.sin(angle)], [-math.sin(angle), math.cos(angle)]])
    allxy = []
    for m in all_mesh:
        m['v'][:, :2] = m['v'][:, :2] @ rot.T
        if m['class'] != 'IfcSpace':
            allxy.append(m['v'][:, :2])
    origin = np.concatenate(allxy).min(0)
    for m in all_mesh:
        m['v'][:, :2] -= origin
    if not storeys:
        bases = sorted({round(float(m['v'][:, 2].min()) / 0.25) * 0.25 for m in all_mesh if m['class'] in ['IfcSlab', 'IfcWall', 'IfcWallStandardCase']})
        heights = []
        for z in bases:
            if not heights or z - heights[-1] > 1.5:
                heights.append(z)
        if not heights:
            heights = [min((float(m['v'][:, 2].min()) for m in all_mesh))]
        for i, z in enumerate(heights):
            records_by_storey['derived' + str(i)] = {'entity': None, 'name': f'Inferred level {i + 1}', 'elevation': z, 'meshes': []}
    levels = sorted(records_by_storey.items(), key=lambda t: (t[1]['elevation'], t[1]['name']))
    for m in all_mesh:
        if m['sg'] in records_by_storey:
            continue
        z = float(m['v'][:, 2].min())
        nearest = min(levels, key=lambda t: abs(t[1]['elevation'] - z))[0]
        records_by_storey[nearest]['meshes'].append(m)
    for index, (sg, row) in enumerate(levels, 1):
        print('START_FLOOR', case, index, flush=True)
        elev = row['elevation']
        nextz = levels[index][1]['elevation'] if index < len(levels) else elev + 2.4
        offset = min(1.2, max(0.15, (nextz - elev) / 2))
        cut = elev + offset
        assigned = row['meshes']
        if not assigned:
            assigned = [m for m in all_mesh if m['v'][:, 2].min() <= cut and m['v'][:, 2].max() >= elev - 0.5]
        items = []
        opening_masks = {}
        for m in all_mesh:
            if m['class'] == 'IfcOpeningElement' and m['v'][:, 2].min() <= cut <= m['v'][:, 2].max():
                pp, _, _ = project(m['v'], m['f'], cut)
                opening_masks.setdefault(m.get('host'), []).append(pp)
        for m in assigned:
            if m['class'] == 'IfcOpeningElement' or m['v'][:, 2].min() > cut + 0.001:
                continue
            if m['class'] in ['IfcFurnishingElement', 'IfcFlowTerminal', 'IfcBuildingElementProxy']:
                vv = m['v'][m['v'][:, 2] <= cut + 0.001]
                p = shapely.MultiPoint(vv[:, :2]).convex_hull if len(vv) > 2 else Polygon()
                if p.geom_type != 'Polygon':
                    p = Polygon()
                ls = []
                areas = []
            else:
                p, ls, areas = project(m['v'], m['f'], cut)
            masks = opening_masks.get(m['guid'])
            if masks:
                mask = union(masks)
                p = p.difference(mask)
                areas = polys(union(areas).difference(mask))
                ls = [LineString(r.coords) for a in areas for r in [a.exterior] + list(a.interiors)]
            if p.is_empty and (not ls):
                continue
            if m['class'] == 'IfcSpace':
                continue
            items.append((m['class'], p, ls, areas))
        if not items:
            for m in assigned:
                if m['class'] in ['IfcSpace', 'IfcOpeningElement']:
                    continue
                p, ls, areas = project(m['v'], m['f'], float(m['v'][:, 2].max()) + 1)
                if not p.is_empty:
                    items.append((m['class'], p, [], []))
        if not items:
            print('EMPTY_DATUM', case, row['name'], flush=True)
            continue
        identifier = f'{case}_floor{index:02d}'
        figure(identifier, items, output_dir)


DRAW_CLASSES = ('IfcWall', 'IfcSlab', 'IfcRoof', 'IfcColumn', 'IfcBeam', 'IfcMember', 'IfcPlate', 'IfcDoor', 'IfcWindow', 'IfcStairFlight', 'IfcRampFlight', 'IfcRailing', 'IfcOpeningElement', 'IfcFurnishingElement', 'IfcSpace')
CROSS_CUT = {'IfcWall', 'IfcWallStandardCase', 'IfcColumn', 'IfcDoor', 'IfcWindow', 'IfcCurtainWall', 'IfcPlate', 'IfcMember'}

def storey_of(product):
    if product.is_a('IfcOpeningElement'):
        voids = product.VoidsElements
        if voids:
            product = voids[0].RelatingBuildingElement
    if product.is_a('IfcSpace'):
        level = E.get_aggregate(product)
        if level and level.is_a('IfcBuildingStorey'):
            return level
    return E.get_container(product, ifc_class='IfcBuildingStorey')

def make_levels(model_name, ifc, scale):
    """Group the architectural and structural labels for each Mendeley floor."""
    rows = []
    for s in ifc.by_type('IfcBuildingStorey'):
        elevation = P.get_local_placement(s.ObjectPlacement)[2, 3] * scale if s.ObjectPlacement else (s.Elevation or 0) * scale
        rows.append(dict(id=s.id(), name=s.Name, z=float(elevation)))
    rows.sort(key=lambda x: x['z'])
    if model_name == MODELS[0]:
        return [dict(name=s['name'], z=s['z'], ids={s['id']}, label=[s['name']], roof=s['name'] == 'F2') for s in rows if s['name'] in {'F1', 'F2'}]
    if model_name == MODELS[2]:
        return [dict(name=s['name'], z=s['z'], ids={s['id']}, label=[s['name']], roof=s['name'] == 'Roof') for s in rows if s['name'] != 'Parapet']
    groups = {}
    for s in rows:
        n = s['name']
        m = re.match('(?:JZ-)?(B\\d\\d|F\\d\\d|JF)-', n)
        if m:
            key = m[1]
        elif n == 'JZ-F1-0.300':
            key = 'F01'
        elif n in {'RF-31.100', 'JZ-RF-31.700'}:
            key = 'RF-31.100'
        elif n in {'RF-32.300', 'JZ-RF-32.900'}:
            key = 'RF-32.300'
        else:
            continue
        level = groups.setdefault(key, dict(name=key, z=s['z'], ids=set(), label=[], roof=key.startswith('RF')))
        level['ids'].add(s['id'])
        level['label'].append(n)
        if n.startswith(key + '-') or n == key:
            level['z'] = s['z']
    return sorted(groups.values(), key=lambda x: x['z'])

def mesh_model(ifc, scale):
    keep = [p for p in ifc.by_type('IfcProduct') if p.Representation and any((p.is_a(cls) for cls in DRAW_CLASSES))]
    settings = G.settings()
    settings.set('use-world-coords', True)
    settings.set('disable-opening-subtractions', True)
    settings.set('mesher-linear-deflection', 0.01)
    settings.set('mesher-angular-deflection', 0.5)
    iterator = G.iterator(settings, ifc, 2, include=keep, geometry_library='hybrid-cgal-simple-opencascade')
    mesh = []
    if iterator.initialize():
        while True:
            shape = iterator.get()
            element = ifc.by_id(shape.id)
            vv = np.array(shape.geometry.verts, dtype=float).reshape(-1, 3)
            ff = np.array(shape.geometry.faces, dtype=int).reshape(-1, 3)
            if len(vv) and len(ff) and np.isfinite(vv).all():
                cls = element.is_a()
                if element.is_a('IfcSlab') and getattr(element, 'PredefinedType', None) == 'ROOF':
                    cls = 'IfcRoof'
                storey = storey_of(element)
                entry = dict(guid=element.GlobalId, name=getattr(element, 'LongName', None) or element.Name or cls, cls=cls, v=vv, f=ff, sid=storey.id() if storey else None, lo=float(vv[:, 2].min()), hi=float(vv[:, 2].max()))
                if cls == 'IfcSpace' and (not getattr(element, 'LongName', None) and re.fullmatch('[\\d. -]+', element.Name or '')):
                    entry['name'] = 'Space ' + element.Name
                if cls == 'IfcOpeningElement':
                    vn = element.VoidsElements
                    entry['host'] = vn[0].RelatingBuildingElement.GlobalId if vn else None
                mesh.append(entry)
            if not iterator.next():
                break
    return (mesh, len(keep) - len(mesh))

def align(mesh):
    votes = np.zeros(90)
    for m in mesh:
        if m['cls'] not in {'IfcWall', 'IfcWallStandardCase'}:
            continue
        q = shapely.MultiPoint(m['v'][:, :2]).minimum_rotated_rectangle
        if q.geom_type != 'Polygon':
            continue
        delta = np.diff(np.array(q.exterior.coords), axis=0)
        lengths = np.linalg.norm(delta, axis=1)
        j = int(np.argmax(lengths))
        if lengths[j] < 0.8:
            continue
        angle = int(round(math.degrees(math.atan2(delta[j, 1], delta[j, 0])))) % 90
        votes[angle] += lengths[j]
    angle = int(np.argmax(votes))
    if angle > 45:
        angle -= 90
    theta = math.radians(angle)
    transform = np.array([[math.cos(theta), math.sin(theta)], [-math.sin(theta), math.cos(theta)]])
    for m in mesh:
        m['v'][:, :2] = m['v'][:, :2] @ transform.T
    anchors = [m['v'][:, :2] for m in mesh if m['cls'] in {'IfcWall', 'IfcWallStandardCase', 'IfcSlab', 'IfcRoof'}]
    origin = np.concatenate(anchors).min(axis=0)
    for m in mesh:
        m['v'][:, :2] -= origin
    return (origin, angle)

def plan_geometry(level, mesh, cut):
    """Subtract openings from their hosts and include walls that span levels."""
    z = level['z']
    roof = level['roof']
    selected = [m for m in mesh if m['cls'] != 'IfcOpeningElement' and (m['sid'] in level['ids'] or (not roof and m['cls'] in CROSS_CUT and (m['lo'] < cut < m['hi'])))]
    include = {m['guid'] for m in selected}
    holes = {}
    for m in mesh:
        if m['cls'] == 'IfcOpeningElement' and m['host'] in include and (m['lo'] <= cut <= m['hi']):
            p, _, _ = project(m['v'], m['f'], cut)
            if not p.is_empty:
                holes.setdefault(m['host'], []).append(p)
    items = []
    for m in selected:
        cls = m['cls']
        if m['lo'] > cut and (not (roof and cls in {'IfcSlab', 'IfcRoof'})) or m['hi'] < z - 0.85:
            continue
        if roof and cls == 'IfcSpace':
            continue
        projection_cut = m['hi'] + 0.01 if roof and cls in {'IfcSlab', 'IfcRoof'} else cut
        p, lines, areas = project(m['v'], m['f'], projection_cut)
        if m['guid'] in holes:
            mask = union(holes[m['guid']])
            p = p.difference(mask)
            areas = polys(union(areas).difference(mask))
            if areas:
                lines = [LineString(r.coords) for a in areas for r in [a.exterior, *a.interiors]]
        if p.is_empty and (not lines):
            continue
        if cls == 'IfcSpace':
            continue
        items.append((cls, p, lines, areas))
    return items

def mendeley(raw, index, output):
    name = MODELS[index]
    case = f'MBL{index}'
    path = raw / (name + '.ifc')
    print('OPEN', case, path, flush=True)
    ifc = I.open(path)
    scale = U.calculate_unit_scale(ifc)
    levels = [level for level in make_levels(name, ifc, scale) if not level['roof']]
    mesh, skipped = mesh_model(ifc, scale)
    print('MESHED', case, len(mesh), 'failed', skipped, flush=True)
    align(mesh)
    for seq, level in enumerate(levels, 1):
        id_ = f'{case}_floor{seq:02d}'
        print('FLOOR', id_, level['label'], flush=True)
        cut = level['z'] + (1.2 if not level['roof'] else 0.65)
        items = plan_geometry(level, mesh, cut)
        if not figure(id_, items, output, True):
            raise RuntimeError(f'No geometry for {id_}')


def projected(m, cut):
    v = m['v']
    tri = v[m['f']]
    polys = []
    for t in tri[np.min(tri[:, :, 2], axis=1) <= cut + 1e-07]:
        clipped = []
        for a, b in zip(t, np.roll(t, -1, axis=0)):
            ia = a[2] <= cut + 1e-09
            ib = b[2] <= cut + 1e-09
            if ia:
                clipped.append(a[:2])
            if ia != ib:
                clipped.append((a + (cut - a[2]) / (b[2] - a[2]) * (b - a))[:2])
        if len(clipped) < 3:
            continue
        p = Polygon(clipped)
        if p.area > 1e-08 and p.is_valid:
            polys.append(p)
    if not polys:
        return None
    return unary_union(polys).simplify(0.003, preserve_topology=True)

def section(m, cut):
    tri = m['v'][m['f']]
    tri = tri[(tri[:, :, 2].min(1) < cut - 1e-08) & (tri[:, :, 2].max(1) > cut + 1e-08)]
    seg = []
    for t in tri:
        points = []
        for a, b in zip(t, np.roll(t, -1, axis=0)):
            if (a[2] - cut) * (b[2] - cut) < 0:
                p = a + (cut - a[2]) / (b[2] - a[2]) * (b - a)
                points.append(tuple(np.round(p[:2], 6)))
        if len(set(points)) == 2:
            seg.append(LineString(points))
    if not seg:
        return ([], [])
    merged = unary_union(seg)
    areas = list(polygonize(merged))
    return (seg, areas)

def draw_first_model(elements, level, title, output):
    bounds = [p.bounds for cls, p, segs, areas in elements if p is not None and (not p.is_empty)]
    xmin = min((b[0] for b in bounds))
    ymin = min((b[1] for b in bounds))
    xmax = max((b[2] for b in bounds))
    ymax = max((b[3] for b in bounds))
    scale = 10 * mm
    margin = 5 * mm
    w = (xmax - xmin) * scale + 2 * margin
    h = (ymax - ymin) * scale + 2 * margin
    tx = margin - xmin * scale
    ty = margin - ymin * scale
    path = output / f'MBL0_floor{level:02d}.pdf'
    c = canvas.Canvas(str(path), pagesize=(w, h))
    c.setTitle(f'GNI model 0 - {title} - figure only')
    c.setAuthor('GNI BIM Dataset - Wang, Fuchs, Wu, Esser, Wrabel and Borrmann (2026). CC BY 4.0.')
    c.setSubject('https://zenodo.org/records/19722012 - derived geometry plan with visible annotations removed')
    for cls, p, segs, areas in elements:
        if cls in ['IfcSlab', 'IfcRoof', 'IfcCovering']:
            path_poly(c, p, tx, ty, scale, '#F2F4F4', '#B8C2C7', 0.35)
    for cls, p, segs, areas in elements:
        if cls in ['IfcSlab', 'IfcRoof', 'IfcCovering']:
            continue
        fill, stroke = ('#E9EFF2', '#8297A1') if cls in ['IfcPlate', 'IfcCurtainWall'] else ('#F7F7F6', '#A1A9AB')
        if cls in ['IfcWall', 'IfcWallStandardCase', 'IfcMember']:
            fill, stroke = ('#E0E5E6', '#78888F')
        path_poly(c, p, tx, ty, scale, fill, stroke, 0.3)
    for cls, p, segs, areas in elements:
        for a in areas:
            path_poly(c, a, tx, ty, scale, '#CED9DD', '#19364A', 0.55)
        c.setStrokeColor(HexColor('#19364A'))
        c.setLineWidth(0.55)
        for s in segs:
            a, b = (s.coords[0], s.coords[-1])
            c.line(tx + a[0] * scale, ty + a[1] * scale, tx + b[0] * scale, ty + b[1] * scale)
    c.save()
    return path

def first_gni_model(path, output):
    """Reproduce the original nine sheets with native openings and full element projections."""
    f = I.open(path)
    levels = sorted(f.by_type('IfcBuildingStorey'), key=lambda x: (x.Elevation or 0, x.GlobalId))
    elevations = [float(P.get_local_placement(s.ObjectPlacement)[2, 3]) * U.calculate_unit_scale(f) for s in levels]
    elevations.append(elevations[-1] + 2.4)
    settings = G.settings()
    settings.set(settings.USE_WORLD_COORDS, True)
    products = [p for p in f.by_type('IfcElement') if not p.is_a('IfcOpeningElement') and p.Representation]
    it = G.iterator(settings, f, 2, include=products)
    meshes = []
    if it.initialize():
        while True:
            sh = it.get()
            p = f.by_id(sh.id)
            s = E.get_container(p)
            vertices = np.array(sh.geometry.verts, dtype=float).reshape((-1, 3))
            faces = np.array(sh.geometry.faces, dtype=np.int32).reshape((-1, 3))
            if len(vertices) and len(faces):
                meshes.append({'guid': p.GlobalId, 'class': p.is_a(), 'name': p.Name, 'storey': s.GlobalId if s else None, 'v': vertices, 'f': faces})
            if not it.next():
                break
    for i, level in enumerate(levels):
        cut = elevations[i] + min(1.2, (elevations[i + 1] - elevations[i]) / 2)
        elements = [(m['class'], projected(m, cut), *section(m, cut)) for m in meshes if m['storey'] == level.GlobalId]
        draw_first_model(elements, i + 1, level.Name, output)
