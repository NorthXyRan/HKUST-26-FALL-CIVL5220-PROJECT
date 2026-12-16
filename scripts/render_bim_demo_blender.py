"""Render comparable roof-hidden presentations of the source BIM round meshes."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ROOT = Path(__file__).resolve().parents[1]
ASPECT = 1.30
STYLE = {
    "exterior_wall": ((0.69, 0.65, 0.57), 0.43, 0),
    "partition": ((0.84, 0.78, 0.67), 0.46, 0),
    "floor": ((0.42, 0.38, 0.32), 0.45, 0),
    "roof": ((0.66, 0.63, 0.57), 0.55, 0),
    "window_frame": ((0.065, 0.105, 0.12), 0.30, 0.55),
    "glazing": ((0.23, 0.49, 0.55), 0.16, 0.12),
    "door": ((0.38, 0.23, 0.14), 0.38, 0),
    "ceramic": ((0.94, 0.92, 0.85), 0.25, 0),
    "seat": ((0.82, 0.87, 0.84), 0.23, 0),
    "metal": ((0.48, 0.54, 0.58), 0.24, 0.62),
    "dark_metal": ((0.06, 0.09, 0.09), 0.26, 0.55),
    "countertop": ((0.18, 0.30, 0.27), 0.33, 0),
    "cabinet": ((0.42, 0.26, 0.14), 0.40, 0),
    "hob": ((0.045, 0.056, 0.06), 0.21, 0.2),
    "structural": ((0.56, 0.53, 0.46), 0.41, 0.15),
    "studio": ((0.53, 0.59, 0.58), 0.57, 0),
}
FEATURE_CATEGORIES = {"ceramic", "seat", "countertop", "cabinet", "hob", "fixture", "plumbing_fixture"}
FEATURE_NAMES = ("toilet", "basin", "sink", "counter", "vanity", "faucet", "shower", "hob", "cabinet", "grab_rail")


def read_json(path):
    return json.loads(path.read_text())


def metric_vertices(obj):
    return [Vector(tuple(value / 1000 for value in point)) for point in obj["vertices"]]


def bounds(points):
    return tuple(Vector(values) for values in zip(*((
        min(point[i] for point in points), max(point[i] for point in points)
    ) for i in range(3))))


def feature_group(obj):
    name = obj["id"].lower()
    return next((word for word in FEATURE_NAMES if word in name), None)


def relevant_features(objects):
    return [obj for obj in objects if obj["category"] in FEATURE_CATEGORIES or feature_group(obj)]


def direction_at(elevation, azimuth):
    elevation, azimuth = math.radians(elevation), math.radians(azimuth)
    return Vector((math.sin(azimuth) * math.cos(elevation),
                   -math.cos(azimuth) * math.cos(elevation), math.sin(elevation)))


def visibility_samples(objects):
    groups = {}
    for obj in relevant_features(objects):
        lo, hi = bounds(metric_vertices(obj))
        key = feature_group(obj) or obj["category"]
        samples = groups.setdefault(key, [])
        for fx, fy in ((0.5, 0.5), (0.27, 0.45), (0.73, 0.55)):
            samples.append(Vector((lo.x + fx * (hi.x - lo.x), lo.y + fy * (hi.y - lo.y), hi.z + 0.018)))
    return list(groups.values())


def wall_tree(objects):
    vertices, faces = [], []
    for obj in objects:
        if obj["category"] not in {"exterior_wall", "partition", "door", "window_frame"}:
            continue
        faces.extend(tuple(len(vertices) + i for i in face) for face in obj["faces"])
        vertices.extend(metric_vertices(obj))
    return BVHTree.FromPolygons(vertices, faces) if faces else None


def select_direction(samples, walls, detail=False):
    if not samples or walls is None:
        return direction_at(79 if detail else 66, -32)

    def merit(elevation, azimuth):
        direction = direction_at(elevation, azimuth)
        clear = [sum(walls.ray_cast(point, direction)[0] is None for point in group) / len(group)
                 for group in samples]
        angle_preference = (85 if detail else 74) - elevation
        return 0.76 * sum(clear) / len(clear) + 0.24 * min(clear) + 0.006 * angle_preference

    elevations = (82, 77, 86) if detail else (65, 72, 76)
    azimuths = (-32, 29, -51, 55, -12, 12, -108, 110, 150, -150)
    elevation, azimuth = max(((e, a) for e in elevations for a in azimuths), key=lambda ea: merit(*ea))
    return direction_at(elevation, azimuth)


def frame_camera(points, direction, minimum_width, padding, anchor=None):
    rotation = (-direction).to_track_quat("-Z", "Y")
    right, up = rotation @ Vector((1, 0, 0)), rotation @ Vector((0, 1, 0))
    projected_x = [point.dot(right) for point in points]
    projected_y = [point.dot(up) for point in points]
    x0, x1 = min(projected_x), max(projected_x)
    y0, y1 = min(projected_y), max(projected_y)
    focus_base = anchor if anchor is not None else sum(points, Vector()) / len(points)
    focus = right * ((x0 + x1) / 2) + up * ((y0 + y1) / 2) + direction * focus_base.dot(direction)
    return focus, direction, max(minimum_width, (x1 - x0) * padding, (y1 - y0) * ASPECT * padding)


def scene_cameras(models):
    objects = models[-1]["objects"]
    all_points = [v for model in models for obj in model["objects"]
                  if obj["category"] != "roof" for v in metric_vertices(obj)]
    lo, hi = bounds(all_points)
    center = (lo + hi) / 2
    long_span = max(hi.x - lo.x, hi.y - lo.y, 2.0)
    samples = visibility_samples(objects)
    walls = wall_tree(objects)
    overview = frame_camera(all_points, select_direction(samples, walls), long_span, 1.14)
    feature_points = [v for obj in relevant_features(objects) for v in metric_vertices(obj)]
    if not feature_points:
        feature_points = all_points
    detail = frame_camera(feature_points, select_direction(samples, walls, detail=True),
                          max(2.20, long_span * 0.40), 1.57, center)
    return center, long_span, lo.z, overview, detail


def make_material(name, style):
    color, roughness, metallic = style
    material = bpy.data.materials.new(name.replace("_", " ").title())
    material.diffuse_color = (*color, 1)
    material.use_nodes = True
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    if name == "glazing":
        shader.inputs["Alpha"].default_value = 0.41
        material.diffuse_color = (*color, 0.41)
    return material


def mesh_object(name, vertices, faces, collection, material):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    mesh.materials.append(material)
    return obj


def studio_lighting(scene, collection, center, span):
    world = bpy.data.worlds.new("Studio ambient")
    world.use_nodes = True
    background = world.node_tree.nodes.get("Background")
    background.inputs["Color"].default_value = (0.77, 0.85, 0.96, 1)
    background.inputs["Strength"].default_value = 0.48
    scene.world = world

    for name, offset, energy, size, color in (
        ("Warm overhead softbox", (-0.60, -0.54, 1.16), 1210, 0.75, (1.0, 0.87, 0.73)),
        ("Cool side fill", (0.84, 0.26, 0.94), 920, 0.89, (0.76, 0.88, 1.0)),
        ("Rear bounce", (-0.20, 0.93, 0.75), 500, 0.56, (1.0, 0.96, 0.90)),
    ):
        light = bpy.data.lights.new(name, "AREA")
        light.energy = energy * (span / 5.8) ** 2
        light.shape = "DISK"
        light.size = span * size
        light.color = color
        obj = bpy.data.objects.new(name, light)
        collection.objects.link(obj)
        obj.location = center + Vector(offset) * span
        obj.rotation_euler = (center - obj.location).to_track_quat("-Z", "Y").to_euler()


def camera_object(name, shot, collection, span):
    target, direction, scale = shot
    data = bpy.data.cameras.new(name)
    data.type = "ORTHO"
    data.ortho_scale = scale
    data.clip_end = max(100, span * 12)
    camera = bpy.data.objects.new(name, data)
    collection.objects.link(camera)
    camera.location = target + direction * max(20, span * 4)
    camera.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
    return camera


def create_scene(model, rig, args):
    center, span, base_z, overview, detail = rig
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version = 0
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    model_collection = bpy.data.collections.new("Source BIM meshes")
    roof_collection = bpy.data.collections.new("Roof slabs")
    studio = bpy.data.collections.new("Presentation studio")
    scene.collection.children.link(model_collection)
    scene.collection.children.link(roof_collection)
    scene.collection.children.link(studio)
    materials = {name: make_material(name, style) for name, style in STYLE.items()}
    mesh_objects = []
    for item in model["objects"]:
        category = item["category"]
        collection = roof_collection if category == "roof" else model_collection
        obj = mesh_object(item["id"], metric_vertices(item), item["faces"], collection,
                          materials.get(category, materials["structural"]))
        obj["category"] = category
        for key, value in item.items():
            if key not in {"id", "vertices", "faces", "category"} and isinstance(value, (str, int, float)):
                obj[key] = value
        if len(item["vertices"]) > 24 and category in {"ceramic", "seat", "metal", "dark_metal"}:
            for polygon in obj.data.polygons:
                polygon.use_smooth = True
        mesh_objects.append(obj)

    extent = max(100, span * 20)
    z = base_z - 0.014
    mesh_object("Studio backdrop", [(-extent, -extent, z), (extent, -extent, z),
                                    (extent, extent, z), (-extent, extent, z)],
                [(0, 1, 2, 3)], studio, materials["studio"])
    studio_lighting(scene, studio, center, span)
    cameras = [camera_object("Full-height wall overview", overview, studio, span),
               camera_object("Fixed fixture inspection", detail, studio, span)]

    scene.render.engine = "CYCLES"
    scene.cycles.samples = args.samples
    scene.cycles.use_denoising = True
    if args.device != "CPU":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = args.device
        prefs.refresh_devices()
        devices = [device for device in prefs.devices if device.type == args.device]
        if not devices:
            raise RuntimeError(f"No {args.device} devices available")
        for device in prefs.devices:
            device.use = device == devices[0]
        scene.cycles.device = "GPU"
    scene.render.threads_mode = "FIXED"
    scene.render.threads = args.threads
    scene.render.resolution_x = args.resolution
    scene.render.resolution_y = round(args.resolution / ASPECT)
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = 0.35
    roof_collection.hide_render = True
    scene["Presentation"] = "Toggle Roof slabs in the Outliner to show the complete BIM in the render or viewport."
    return scene, cameras, roof_collection, mesh_objects


def save_bim(scene, camera, roof, objects, directory):
    scene.camera = camera
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    if objects:
        bpy.context.view_layer.objects.active = objects[0]
    export = directory / "final.tmp.glb"
    bpy.ops.export_scene.gltf(filepath=str(export), export_format="GLB", use_selection=True,
                              export_cameras=False, export_lights=False, export_extras=True)
    export.replace(directory / "final.glb")
    bpy.ops.object.select_all(action="DESELECT")
    roof.hide_viewport = True
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.region_3d.view_perspective = "CAMERA"
                area.spaces.active.overlay.show_overlays = False
                area.spaces.active.shading.color_type = "MATERIAL"
    scene.render.filepath = "//overview.png"
    output = directory / "final.tmp.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    output.replace(directory / "final.blend")


def render_scene(scene_spec, args):
    revisions = sorted(scene_spec["rounds"], key=lambda item: item["round"])
    paths = [ROOT / item["model"] for item in revisions]
    models = [read_json(path) for path in paths]
    if any(model.get("units", "mm") != "mm" for model in models):
        raise ValueError(f'Expected millimetres in {scene_spec["id"]}')
    directory = args.out / scene_spec["id"]
    directory.mkdir(parents=True, exist_ok=True)
    rig = scene_cameras(models)
    manifest_path = directory / "render_manifest.json"
    manifest = {
        "scene_id": scene_spec["id"],
        "blender": bpy.app.version_string,
        "renderer_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "resolution": [args.resolution, round(args.resolution / ASPECT)],
        "samples": args.samples,
        "device": args.device,
        "hidden_bim_categories": ["roof"],
        "view_transform": "AgX",
        "overview": dict(zip(("target_m", "direction", "width_m"),
                             (list(rig[3][0]), list(rig[3][1]), rig[3][2]))),
        "detail": dict(zip(("target_m", "direction", "width_m"),
                           (list(rig[4][0]), list(rig[4][1]), rig[4][2]))),
        "rounds": [{"round": revision["round"], "model": revision["model"],
                    "model_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "mesh_count": len(model["objects"]),
                    "partition_mesh_count": sum(obj["category"] == "partition" for obj in model["objects"])}
                   for revision, path, model in zip(revisions, paths, models)],
    }
    output_names = ["final.blend", "final.glb"]
    for revision in revisions:
        output_names.extend(f'{prefix}_{revision["round"]}.png' for prefix in ("round", "detail"))
    if args.skip_existing and manifest_path.is_file() and read_json(manifest_path) == manifest:
        if all((directory / name).is_file() for name in output_names):
            print(f'Using existing {scene_spec["id"]} renders', flush=True)
            return

    for revision, model in zip(revisions, models):
        number = revision["round"]
        scene, cameras, roof, objects = create_scene(model, rig, args)
        for prefix, camera in zip(("round", "detail"), cameras):
            image_path = directory / f"{prefix}_{number}.png"
            temp_path = image_path.with_suffix(".tmp.png")
            scene.camera = camera
            scene.render.filepath = str(temp_path)
            bpy.ops.render.render(write_still=True)
            temp_path.replace(image_path)
        if revision is revisions[-1]:
            save_bim(scene, cameras[0], roof, objects, directory)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--resolution", type=int, default=1200)
    parser.add_argument("--samples", type=int, default=24)
    parser.add_argument("--threads", type=int, default=12)
    parser.add_argument("--device", choices=("CPU", "CUDA", "OPTIX"), default="CPU")
    parser.add_argument("--only-scene")
    parser.add_argument("--skip-existing", action="store_true")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if min(args.resolution, args.samples, args.threads) < 1:
        parser.error("resolution, samples and threads must be positive")
    args.out = args.out.resolve()
    scenes = read_json(args.summary)["scenes"]
    if args.only_scene:
        scenes = [scene for scene in scenes if scene["id"] == args.only_scene]
    if not scenes:
        parser.error("no matching scene in the summary")
    for scene in scenes:
        render_scene(scene, args)


if __name__ == "__main__":
    main()
