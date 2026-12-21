"""Import/export Hamsterball .MESH model files (Blender side).

Format I/O lives in meshworld_mesh (pure python, no bpy). This module
only converts between parsed groups and Blender objects.
"""
import bpy
import os
from mathutils import Vector

from . import meshworld_format as fmt
from . import meshworld_mesh as meshio
from .meshworld_material import make_material
from .meshworld_export import (
    generate_vertex_strips,
    object_material_groups,
    plan_textures,
    strip_blender_suffix,
    show_warning,
    write_textures,
)


def _triangulate_strip(verts):
    """Yield triangles from one inline-vert strip, game winding order."""
    n = len(verts)
    for i in range(n - 2):
        if i % 2 == 0:
            yield (verts[i + 2], verts[i + 1], verts[i])
        else:
            yield (verts[i + 1], verts[i + 2], verts[i])


def import_mesh(filepath, custom_texture_dir=""):
    with open(filepath, "rb") as f:
        data = f.read()
    groups, _bbox_min, _bbox_max = meshio.read_mesh(data)

    base = os.path.basename(filepath)
    if "." in base:
        base = base[:base.rfind(".")]
    coll = bpy.data.collections.new(base or "Mesh")
    bpy.context.scene.collection.children.link(coll)

    for g in groups:
        name = g["name"] or "Group"
        all_verts = []  # (pos, normal, uv)
        all_faces = []
        vert_index_map = {}

        for s in g["strips"]:
            for tri in _triangulate_strip(s["verts"]):
                face = []
                for v in tri:
                    key = (
                        round(v["X"], 6), round(v["Y"], 6), round(v["Z"], 6),
                        round(v["NX"], 6), round(v["NY"], 6), round(v["NZ"], 6),
                        round(v["U"], 6), round(v["V"], 6),
                    )
                    if key not in vert_index_map:
                        pos = fmt.convert_in_vertex((v["X"], v["Y"], v["Z"]))
                        norm = fmt.normal_convert_in_vertex((v["NX"], v["NY"], v["NZ"]))
                        vert_index_map[key] = len(all_verts)
                        uv = fmt.flip_uv_v(v["U"], v["V"])
                        all_verts.append((pos, norm, uv))
                    face.append(vert_index_map[key])
                all_faces.append(tuple(face))

        if not all_faces:
            continue

        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([v[0] for v in all_verts], [], all_faces)
        mesh.update()
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        mesh.update()

        mesh.normals_split_custom_set_from_vertices([v[1] for v in all_verts])
        uv_layer = mesh.uv_layers.new(name="UVMap")
        for face in mesh.polygons:
            for loop_idx in face.loop_indices:
                vert_idx = mesh.loops[loop_idx].vertex_index
                uv_layer.data[loop_idx].uv = all_verts[vert_idx][2]

        obj = bpy.data.objects.new(name, mesh)
        # The authored center can differ from both the origin and vertex mean.
        # meshio already arranged the axes in Blender order, still in game units.
        obj["mw_mesh_center"] = g["center"]
        coll.objects.link(obj)

        texture_path = fmt.find_texture_path(g["texture"], filepath, custom_texture_dir)
        mat = make_material(
            name=name,
            diffuse=g["diffuse"],
            ambient=g["ambient"],
            specular=g["specular"],
            emissive=g["emissive"],
            power=g["power"],
            has_reflection=g["has_reflection"],
            texture_path=texture_path,
            texture_name=g["texture"],
        )
        obj.data.materials.append(mat)

    return {"FINISHED"}


def export_mesh(filepath):
    objs = [
        o for o in bpy.context.selected_objects
        if o.type == "MESH" and o.data and o.data.polygons
    ]
    if not objs:
        show_warning("MESH Export",
                     "Select at least one mesh object to export.")
        return

    # Scene order for determinism
    order = {o.name: i for i, o in enumerate(bpy.context.scene.objects)}
    objs.sort(key=lambda o: order.get(o.name, 0))

    groups = []
    all_positions = []

    for obj in objs:
        for material, verts, triangles in object_material_groups(obj, default_uv=(1.0, 0.0)):
            strips = [{"triangle_count": len(strip) - 2, "verts": [verts[i] for i in strip]}
                      for strip in generate_vertex_strips(triangles)]
            positions = [(v["X"], v["Z"], v["Y"]) for v in verts]
            all_positions.extend(positions)
            if "mw_mesh_center" in obj:
                world = obj.matrix_world
                center = world.to_3x3() @ Vector(obj["mw_mesh_center"]) + world.translation * 50.0
            else:
                # New Blender parts have no authored center. Average in game units.
                center = tuple(sum(axis) / len(positions) for axis in zip(*positions))
            groups.append({
                **material,
                "name": strip_blender_suffix(obj.name),
                "center": center,
                "strips": strips,
            })

    if not groups:
        show_warning("MESH Export", "Selected objects have no geometry.")
        return

    xs = [p[0] for p in all_positions]
    ys = [p[1] for p in all_positions]
    zs = [p[2] for p in all_positions]
    # meshio.write_mesh expects Blender-order triples, converts to file order.
    bbox_min = (min(xs), min(ys), min(zs))
    bbox_max = (max(xs), max(ys), max(zs))

    copies = plan_textures(filepath, groups)
    with fmt.atomic_output(filepath) as f:
        meshio.write_mesh(f, groups, bbox_min, bbox_max)
        write_textures(copies)
