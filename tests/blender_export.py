"""Run with blender -b --factory-startup --python-exit-code 1 -P tests/blender_export.py."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import io_scene_meshworld as addon
from io_scene_meshworld import meshworld_export as export
from io_scene_meshworld import meshworld_import as importer
from io_scene_meshworld import meshworld_meshops as models


def check_export(folder):
    level = folder / "test.MESHWORLD"
    model = folder / "test.MESH"
    bpy.ops.object.empty_add(location=(1, 2, 3))
    start = bpy.context.object
    start.name = "REF:START1-1"
    start.meshworld.is_ref_point = True
    importer.build_light(dict(position=(4, 2, 1), direction=(5, 3, -2),
                              type=0, color=(1, 1, 1)))
    bpy.ops.mesh.primitive_cube_add()
    cube = bpy.context.object
    bpy.context.view_layer.update()
    export.export_meshworld(str(level))  # No material slots
    original = level.read_bytes()
    assert original
    with patch.object(export, "write_vertices_and_meshes", side_effect=OSError("test failure")):
        try:
            export.export_meshworld(str(level))
        except OSError as exc:
            assert str(exc) == "test failure"
        else:
            raise AssertionError("Expected a failed export")
    assert level.read_bytes() == original
    assert not list(folder.glob("*.tmp"))

    colors = [(1, 0, 0, 1), (0, 0, 1, 1)]
    for color in colors:
        mat = bpy.data.materials.new("Test")
        mat.diffuse_color = color
        cube.data.materials.append(mat)
    for face in cube.data.polygons:
        face.material_index = face.index % 2
        face.use_smooth = True
    normal = Vector((1, 2, 3)).normalized()
    cube.data.normals_split_custom_set_from_vertices([normal] * len(cube.data.vertices))
    cube.scale = (1, 2, 3)
    bpy.context.view_layer.update()
    export.export_meshworld(str(level))
    models.export_mesh(str(model))
    groups, _, _ = models.meshio.read_mesh(model.read_bytes())
    assert {g["diffuse"] for g in groups} == set(colors)
    assert all(sum(s["triangle_count"] for s in g["strips"]) == 6 for g in groups)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    importer.import_meshworld(str(level))
    bpy.context.view_layer.update()
    objects = bpy.context.scene.objects
    assert tuple(objects["REF:START1-1"].location) == (1, 2, 3)
    sun = next(o for o in objects if o.type == "LIGHT")
    assert tuple(sun.location) == (4, 2, 1)
    target = sun.location + sun.rotation_euler.to_matrix() @ Vector((0, 0, -sun["mw_target_distance"]))
    assert (target - Vector((5, 3, -2))).length < 1e-5
    meshes = [o for o in objects if o.type == "MESH"]
    assert len(meshes) == 2
    assert {tuple(o.active_material.diffuse_color) for o in meshes} == set(colors)
    for obj in meshes:
        assert len(obj.data.polygons) == 6
        for loop in obj.data.loops:
            assert loop.normal.angle(Vector((1, 1, 1))) < 0.003


def check_model(folder):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(location=(1, 2, 3))
    obj = bpy.context.object
    mat = bpy.data.materials.new("JPEG")
    mat.use_nodes = True
    mat.meshworld.meshworld_texture = "part.jpg"
    obj.data.materials.append(mat)
    source = folder / "part.jpg"
    image = bpy.data.images.new("part", width=2, height=2)
    image.filepath_raw = str(source)
    image.file_format = "JPEG"
    image.save()
    mat.node_tree.nodes.new("ShaderNodeTexImage").image = image
    bpy.context.view_layer.update()
    model = folder / "part.MESH"
    models.export_mesh(str(model))
    groups, lo, hi = models.meshio.read_mesh(model.read_bytes())
    assert groups[0]["center"] == (50, 100, 150)
    assert groups[0]["texture"] == "part.jpg"
    assert (folder / "textures" / "part.jpg").read_bytes() == source.read_bytes()

    # Authored centers can be unrelated to the geometry's centroid.
    groups[0]["center"] = (2, 3, 4)
    # The game uses material intensities above the color slider range.
    intensities = {
        "specular": (7.25, 7.25, 7.25, 0.5),
        "ambient": (1.5, 0.25, 0.0, 1.0),
        "emissive": (0.0, 2.5, 4.0, 1.0),
    }
    groups[0].update(intensities)
    with model.open("wb") as stream:
        models.meshio.write_mesh(stream, groups, lo, hi)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    models.import_mesh(str(model), str(folder / "textures"))
    obj = next(iter(bpy.context.scene.objects))
    obj.select_set(True)
    obj.location = (1, 2, 3)
    obj.scale = (2, 3, 4)
    bpy.context.view_layer.update()
    models.export_mesh(str(model))
    groups, _, _ = models.meshio.read_mesh(model.read_bytes())
    for field, expected in intensities.items():
        assert groups[0][field] == expected, field
    assert groups[0]["center"] == (54, 109, 166)
    assert groups[0]["texture"] == "part.jpg"


if __name__ == "__main__":
    if not bpy.app.background:
        raise RuntimeError("Run only in a fresh background Blender process")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon.register()
    with TemporaryDirectory() as directory:
        check_export(Path(directory))
        check_model(Path(directory))
    print("Export regression checks passed")
