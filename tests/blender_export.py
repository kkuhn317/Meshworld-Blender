"""Run with blender -b --factory-startup --python-exit-code 1 -P tests/blender_export.py."""
import io
import math
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import bpy
from mathutils import Matrix, Vector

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


def check_emission(folder):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.object.empty_add()
    start = bpy.context.object
    start.name = "REF:START1-1"
    start.meshworld.is_ref_point = True
    bpy.ops.mesh.primitive_cube_add()
    mat = bpy.data.materials.new("Glow")
    mat.use_nodes = True
    bpy.context.object.data.materials.append(mat)
    mw = mat.meshworld
    tree = mat.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    color = shader.inputs["Emission Color"]
    strength = shader.inputs["Emission Strength"]
    model = folder / "glow.MESH"
    level = folder / "glow.MESHWORLD"

    def check_files(expected):
        assert tuple(mw.emissive_display) == expected
        models.export_mesh(str(model))
        groups, _, _ = models.meshio.read_mesh(model.read_bytes())
        assert groups[0]["emissive"] == expected
        export.export_meshworld(str(level))
        reader = importer.fmt.MeshWorldReader(level.read_bytes())
        importer.read_ref_points(reader)
        importer.read_splines(reader)
        importer.read_lights(reader)
        reader.read_bytes(24)  # Background and ambient
        reader.read_bytes(reader.read_s32() * 32)
        reader.read_bytes(24)  # Root bounds
        assert reader.read_s32() == 1
        assert importer.read_mesh_node(reader)["geoms"][0]["emissive"] == expected

    color.default_value = (1, 0, 0, 1)
    strength.default_value = 5
    check_files((5, 0, 0, 1))
    mw.emissive_display = (0, 0.5, 0, 0.25)
    assert tuple(color.default_value) == (0, 0.5, 0, 1)
    assert strength.default_value == 1
    check_files((0, 0.5, 0, 0.25))
    strength.default_value = 0
    check_files((0, 0, 0, 0.25))

    # Preserve linked shader inputs. A game material stores one constant.
    tree.links.new(tree.nodes.new("ShaderNodeRGB").outputs[0], color)
    mw.emissive_display = (0.25, 1, 2, 1)
    assert color.is_linked and strength.default_value == 0
    check_files((0.25, 1, 2, 1))

    emission = tree.nodes.new("ShaderNodeEmission")
    output = tree.get_output_node("ALL")
    tree.links.new(emission.outputs[0], output.inputs["Surface"])
    emission.inputs["Color"].default_value = (0, 0.5, 1, 1)
    emission.inputs["Strength"].default_value = 4
    check_files((0, 2, 4, 1))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    importer.import_meshworld(str(level))
    mesh = next(o for o in bpy.context.scene.objects if o.type == "MESH")
    mat = mesh.active_material
    shader = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    assert tuple(shader.inputs["Emission Color"].default_value) == (0, 2, 4, 1)
    assert shader.inputs["Emission Strength"].default_value == 1
    assert tuple(mat.meshworld.emissive_display) == (0, 2, 4, 1)

    # Reproduce the old double-scaled preview on an existing material.
    mat.meshworld.emission_synced = False
    shader.inputs["Emission Strength"].default_value = 4
    assert tuple(mat.meshworld.emissive_display) == (0, 2, 4, 1)


def check_material_sync(folder):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.object.empty_add()
    bpy.context.object.name = "REF:START1-1"
    bpy.context.object.meshworld.is_ref_point = True
    bpy.ops.mesh.primitive_cube_add()
    cube = bpy.context.object
    mat = bpy.data.materials.new("Tint")
    mat.use_nodes = True
    cube.data.materials.append(mat)
    mw = mat.meshworld
    tree = mat.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    base = shader.inputs["Base Color"]
    alpha = shader.inputs["Alpha"]
    base.default_value = (1, 0, 0, 1)
    alpha.default_value = 0.25
    assert export.get_meshworld_material_data(mat)["diffuse"] == (1, 0, 0, 0.25)

    mw.diffuse = (0, 1, 0, 0.5)
    assert tuple(mat.diffuse_color) == (0, 1, 0, 0.5)
    assert base.default_value[:3] == (0, 1, 0) and alpha.default_value == 0.5
    mw.specular = (0, 2, 4, 1)
    mw.power = 30
    assert shader.inputs["Specular Tint"].default_value[:3] == (0, 0.5, 1)
    assert shader.inputs["Roughness"].default_value == 0.5
    assert tuple(mw.specular) == (0, 2, 4, 1)
    bpy.context.view_layer.update()
    base.default_value = (0, 0, 1, 1)
    alpha.default_value = 0.75
    bpy.context.view_layer.update()
    assert tuple(mat.diffuse_color) == tuple(mw.diffuse) == (0, 0, 1, 0.75)
    mat.diffuse_color = (1, 1, 0, 0.25)
    bpy.context.view_layer.update()
    assert base.default_value[:3] == (1, 1, 0) and alpha.default_value == 0.25

    for name in ("unused", "connected"):
        image = bpy.data.images.new(name, width=2, height=2)
        image.filepath_raw = str(folder / (name + ".png"))
        image.file_format = "PNG"
        image.save()
        tex = tree.nodes.new("ShaderNodeTexImage")
        tex.image = image
    tree.links.new(tex.outputs["Color"], base)
    tree.links.new(tex.outputs["Alpha"], alpha)
    mw.diffuse = (0.25, 1, 0.5, 1)
    mw.diffuse[3] = 0.5
    tint = base.links[0].from_node
    opacity = alpha.links[0].from_node
    assert tint.blend_type == opacity.operation == "MULTIPLY"
    assert tint.inputs[1].links[0].from_node == tex
    assert opacity.inputs[0].links[0].from_socket == tex.outputs["Alpha"]
    assert tint.inputs[2].default_value[:3] == (0.25, 1, 0.5)
    assert opacity.inputs[1].default_value == 0.5
    assert sum(bool(n.get("mw_tint")) for n in tree.nodes) == 2

    model = folder / "tint.MESH"
    level = folder / "tint.MESHWORLD"
    models.export_mesh(str(model))
    export.export_meshworld(str(level))
    groups, _, _ = models.meshio.read_mesh(model.read_bytes())
    assert groups[0]["diffuse"] == (0.25, 1, 0.5, 0.5)
    assert groups[0]["texture"] == "connected.png"
    assert not (folder / "textures" / "unused.png").exists()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    importer.import_meshworld(str(level), str(folder / "textures"))
    mesh = next(o for o in bpy.context.scene.objects if o.type == "MESH")
    mat = mesh.active_material
    assert tuple(mat.meshworld.diffuse) == (0.25, 1, 0.5, 0.5)
    assert tuple(mat.diffuse_color) == tuple(mat.meshworld.diffuse)
    assert sum(bool(n.get("mw_tint")) for n in mat.node_tree.nodes) == 2
    assert mat.meshworld.meshworld_texture == "connected.png"


def check_texture_collisions(folder):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.object.empty_add()
    bpy.context.object.name = "REF:START1-1"
    bpy.context.object.meshworld.is_ref_point = True
    bpy.ops.mesh.primitive_cube_add()
    obj = bpy.context.object
    images = []
    for index, name in enumerate(("floor.png", "floor.png", "floor_2.png")):
        path = folder / str(index) / name
        path.parent.mkdir()
        image = bpy.data.images.new("Floor", width=2, height=2)
        image.pixels[:] = [index == 0, index == 1, index == 2, 1] * 4
        image.filepath_raw = str(path)
        image.file_format = "PNG"
        image.save()
        images.append(image)
    originals = [Path(im.filepath_raw).read_bytes() for im in images]
    assert len(set(originals)) == 3
    for index in (0, 1, 0, 2):
        mat = bpy.data.materials.new("Surface")
        mat.use_nodes = True
        mat.node_tree.nodes.new("ShaderNodeTexImage").image = images[index]
        obj.data.materials.append(mat)

    def verify(directory, slots, expected):
        directory.mkdir()
        textures = directory / "textures"
        for face in obj.data.polygons:
            face.material_index = face.index % len(slots)
        bpy.context.view_layer.update()
        for suffix in ("MESH", "MESHWORLD"):
            path = directory / ("test." + suffix)
            for _ in range(2):
                if suffix == "MESH":
                    models.export_mesh(str(path))
                    groups, _, _ = models.meshio.read_mesh(path.read_bytes())
                else:
                    export.export_meshworld(str(path))
                    reader = importer.fmt.MeshWorldReader(path.read_bytes())
                    importer.read_ref_points(reader)
                    importer.read_splines(reader)
                    importer.read_lights(reader)
                    reader.read_bytes(24)
                    reader.read_bytes(reader.read_s32() * 32)
                    reader.read_bytes(24)
                    assert reader.read_s32() == 1
                    groups = importer.read_mesh_node(reader)["geoms"]
                assert [g["texture"] for g in groups] == expected
                assert {f.name for f in textures.iterdir()} == set(expected)
                for name, index in zip(expected, slots):
                    assert (textures / name).read_bytes() == originals[index]

    verify(folder / "pair", [0, 1, 0], ["floor.png", "floor_2.png", "floor.png"])
    verify(folder / "reserved", [0, 1, 0, 2],
           ["floor.png", "floor_3.png", "floor.png", "floor_2.png"])
    # A different export in this directory already owns floor.png.
    shared = folder / "pair"
    protected = shared / "textures" / "floor.png"
    for face in obj.data.polygons:
        face.material_index = 3
    obj.data.materials[3].meshworld.meshworld_texture = "FLOOR.png"
    bpy.context.view_layer.update()
    other = shared / "other.MESH"
    models.export_mesh(str(other))
    groups, _, _ = models.meshio.read_mesh(other.read_bytes())
    assert groups[0]["texture"] == "FLOOR_3.png"
    assert protected.read_bytes() == originals[0]
    assert (shared / "textures" / "FLOOR_3.png").read_bytes() == originals[2]
    assert obj.data.materials[3].meshworld.meshworld_texture == "FLOOR.png"
    obj.data.materials[3].meshworld.meshworld_texture = ""
    assert all(not mat.meshworld.meshworld_texture for mat in obj.data.materials)
    assert [Path(im.filepath_raw).read_bytes() for im in images] == originals


def check_reference_rotations():
    bpy.ops.wm.read_factory_settings(use_empty=True)

    def read_back(obj):
        bpy.context.view_layer.update()
        data = io.BytesIO()
        export.write_ref_points(export.fmt.MeshWorldWriter(data), [obj])
        reader = importer.fmt.MeshWorldReader(data.getvalue())
        return importer.read_ref_points(reader)[0]["rotation"]

    def expected(angles):
        y, z, x = map(math.radians, angles)
        return (Matrix.Rotation(y, 3, "Y") @ Matrix.Rotation(x, 3, "X")
                @ Matrix.Rotation(z, 3, "Z"))

    def check_matrix(a, b):
        assert all((u - v).length < 2e-6 for u, v in zip(a, b)), (a, b)

    for values in [(25, 0, 0), (0, 90, 0), (0, 0, 15), (-90, -180, 0),
                   (31, -65, 22), (-135, 180, 90), (15, 20, 125),
                   (-180, 0, float("nan"))]:
        importer.build_ref_point(dict(name="REF:Test", position=(0, 0, 0),
                                      rotation=values, properties=None))
        obj = bpy.context.object
        clean = tuple(v if math.isfinite(v) else 0 for v in values)
        assert read_back(obj) == clean
        check_matrix(obj.matrix_world.to_3x3(), expected(clean))

    obj.rotation_euler = tuple(map(math.radians, (90, 20, 30)))
    assert math.dist(read_back(obj), (20, 30, 90)) < 1e-5

    # Edited references must be serialized in the same order even with a
    # rotated parent or a different Blender rotation display mode.
    parent = bpy.data.objects.new("Parent", None)
    bpy.context.collection.objects.link(parent)
    parent.rotation_euler.z = 0.6
    obj.parent = parent
    obj.rotation_euler = (0.25, -0.4, 0.9)
    for mode in ("XYZ", "ZYX", "QUATERNION", "AXIS_ANGLE"):
        obj.rotation_mode = mode
        check_matrix(expected(read_back(obj)), obj.matrix_world.to_3x3())


if __name__ == "__main__":
    if not bpy.app.background:
        raise RuntimeError("Run only in a fresh background Blender process")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon.register()
    with TemporaryDirectory() as directory:
        check_export(Path(directory))
        check_model(Path(directory))
        check_emission(Path(directory))
        check_material_sync(Path(directory))
        check_texture_collisions(Path(directory))
    check_reference_rotations()
    print("Export regression checks passed")
