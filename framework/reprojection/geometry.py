"""Small, dependency-free geometric projection backend (all lengths in mm).

``section`` intersects triangles with a fixed plane. ``outline`` extracts mesh
silhouette and open-boundary edges under orthographic projection. It is *not* a
hidden-surface renderer: concave/self-occluded silhouettes and overlapping objects
can expose edges that a BIM elevation would hide. Use section views for the pilot
where possible; externally exported BIM linework can also be evaluated directly.

Meshes must use consistently wound, nondegenerate triangles. The view frame fixes
origin, scale and orientation; no candidate-specific fitting is performed.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict

EPS = 1e-7


def vector(value, dimension: int, label: str) -> tuple[float, ...]:
    if not isinstance(value, (list, tuple)) or len(value) != dimension:
        raise ValueError(f"{label} must be a {dimension}-vector")
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x)
           for x in value):
        raise ValueError(f"{label} must contain finite numbers")
    return tuple(float(x) for x in value)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def norm(a):
    return math.sqrt(dot(a, a))


def view_frame(view: dict):
    if not isinstance(view, dict) or not isinstance(view.get("frame"), dict):
        raise ValueError("view must have a frame")
    f = view["frame"]
    origin = vector(f.get("origin_mm"), 3, "frame.origin_mm")
    u, v, n = (vector(f.get(k), 3, f"frame.{k}") for k in ("u", "v", "normal"))
    if any(abs(norm(a) - 1.0) > 1e-6 for a in (u, v, n)):
        raise ValueError("frame axes must be unit vectors (no scale fitting)")
    if any(abs(dot(a, b)) > 1e-6 for a, b in ((u, v), (u, n), (v, n))):
        raise ValueError("frame axes must be mutually perpendicular")
    projection = view.get("projection")
    if not isinstance(projection, dict) or projection.get("mode") not in ("section", "outline"):
        raise ValueError("projection.mode must be 'section' or 'outline'")
    offset = projection.get("plane_offset_mm", 0)
    if isinstance(offset, bool) or not isinstance(offset, (int, float)) or not math.isfinite(offset):
        raise ValueError("projection.plane_offset_mm must be finite")
    return origin, u, v, n, float(offset), projection["mode"]


def _mesh(obj: dict):
    if not isinstance(obj, dict) or not isinstance(obj.get("category"), str) or not obj["category"]:
        raise ValueError("each scene object requires a nonempty category")
    if not isinstance(obj.get("vertices"), list) or not isinstance(obj.get("faces"), list):
        raise ValueError("each scene object requires vertices and triangular faces lists")
    vertices = [vector(p, 3, "mesh vertex") for p in obj["vertices"]]
    # Weld exact duplicates so common triangle-soup exports do not expose every
    # triangle's edge as an open boundary. Never change the supplied coordinates.
    unique, remap, by_point = [], [], {}
    for p in vertices:
        if p not in by_point:
            by_point[p] = len(unique)
            unique.append(p)
        remap.append(by_point[p])
    faces, normals, edge_uses = [], [], defaultdict(list)
    seen_faces = set()
    for face in obj["faces"]:
        if not isinstance(face, (list, tuple)) or len(face) != 3:
            raise ValueError("mesh faces must be triangles")
        if any(isinstance(i, bool) or not isinstance(i, int) or i < 0 or i >= len(vertices) for i in face):
            raise ValueError("mesh face has an invalid vertex index")
        ids = tuple(remap[i] for i in face)
        if len(set(ids)) != 3:
            raise ValueError("mesh has a degenerate triangle")
        key = tuple(sorted(ids))
        if key in seen_faces:
            raise ValueError("mesh has duplicate triangles")
        seen_faces.add(key)
        a, b, c = (unique[i] for i in ids)
        normal = cross(sub(b, a), sub(c, a))
        length = norm(normal)
        if length <= EPS:
            raise ValueError("mesh has a degenerate triangle")
        normal = tuple(x / length for x in normal)
        fi = len(faces)
        faces.append(ids)
        normals.append(normal)
        for i, j in ((ids[0], ids[1]), (ids[1], ids[2]), (ids[2], ids[0])):
            edge_uses[tuple(sorted((i, j)))].append((fi, i < j))
    for uses in edge_uses.values():
        if len(uses) > 2:
            raise ValueError("mesh contains a non-manifold edge")
        if len(uses) == 2 and uses[0][1] == uses[1][1]:
            raise ValueError("mesh triangles have inconsistent winding")
    return unique, faces, normals, edge_uses


def _section(vertices, faces, origin, normal, offset):
    distances = [dot(sub(p, origin), normal) - offset for p in vertices]
    segments = []
    coplanar_edges = Counter()
    for face in faces:
        d = [distances[i] for i in face]
        if all(abs(x) <= EPS for x in d):
            for i, j in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
                coplanar_edges[tuple(sorted((i, j)))] += 1
            continue
        points = []
        for k in range(3):
            i, j = face[k], face[(k + 1) % 3]
            a, b = vertices[i], vertices[j]
            da, db = distances[i], distances[j]
            if abs(da) <= EPS:
                points.append(a)
            if (da > EPS and db < -EPS) or (da < -EPS and db > EPS):
                t = da / (da - db)
                points.append(tuple(x + t * (y - x) for x, y in zip(a, b)))
        unique = []
        for p in points:
            if not any(norm(sub(p, q)) <= EPS for q in unique):
                unique.append(p)
        if len(unique) == 2 and norm(sub(unique[0], unique[1])) > EPS:
            segments.append((unique[0], unique[1]))
    # A plane coincident with a triangulated face produces its boundary only.
    segments.extend((vertices[i], vertices[j]) for (i, j), count in coplanar_edges.items() if count == 1)
    return segments


def _outline(vertices, normals, edge_uses, normal):
    segments = []
    for (i, j), uses in edge_uses.items():
        signs = [dot(normals[fi], normal) for fi, _ in uses]
        boundary = len(uses) == 1
        crossing = min(signs) < -EPS and max(signs) > EPS
        tangent = any(abs(s) <= EPS for s in signs) and any(abs(s) > EPS for s in signs)
        if boundary or crossing or tangent:
            segments.append((vertices[i], vertices[j]))
    return segments


def project_scene(scene: dict, view: dict) -> list[dict]:
    """Return category-labelled 2D line segments in the view's fixed mm frame.

    ``scene`` is ``{units: "mm", objects: [{id, category, vertices, faces}]}``.
    ``faces`` use zero-based indices and consistently wound triangles. Objects may
    be empty (a genuinely empty prediction), but invalid geometry raises ValueError.
    Object IDs are retained only for diagnostics, never used for matching scores.
    """
    origin, u, v, normal, offset, mode = view_frame(view)
    if not isinstance(scene, dict) or scene.get("units") != "mm":
        raise ValueError("scene.units must be 'mm'; convert before evaluation")
    if not isinstance(scene.get("objects"), list):
        raise ValueError("scene.objects must be a list")
    output, seen = [], set()
    for oi, obj in enumerate(scene["objects"]):
        vertices, faces, normals, edge_uses = _mesh(obj)
        lines = (_section(vertices, faces, origin, normal, offset) if mode == "section"
                 else _outline(vertices, normals, edge_uses, normal))
        for a, b in lines:
            points = [tuple(dot(sub(p, origin), axis) for axis in (u, v)) for p in (a, b)]
            if norm(sub(points[1], points[0])) <= EPS:
                continue
            key = (obj["category"], *sorted(tuple(round(x, 6) for x in p) for p in points))
            if key in seen:
                continue
            seen.add(key)
            output.append({"id": f"{obj.get('id', oi)}:{len(output)}", "category": obj["category"],
                           "points_mm": [list(p) for p in points], "closed": False})
    return output
