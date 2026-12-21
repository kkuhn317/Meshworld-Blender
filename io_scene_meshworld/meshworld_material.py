"""Material creation and property application."""
import bpy
import os
from . import meshworld_format as fmt


PIXELATED_SUBSTRINGS = ("checker", "brick")


def texture_interpolation(texture_name):
    """Closest (pixelated) for checker/brick-style textures, Linear otherwise."""
    base = (texture_name or "").lower()
    for sub in PIXELATED_SUBSTRINGS:
        if sub in base:
            return "Closest"
    return "Linear"


def surface_shader(mat):
    if mat.use_nodes and mat.node_tree:
        output = mat.node_tree.get_output_node("ALL")
        if output and output.inputs["Surface"].is_linked:
            return output.inputs["Surface"].links[0].from_node


def principled_shader(mat):
    node = surface_shader(mat)
    if node and node.type == "BSDF_PRINCIPLED":
        return node


def diffuse_inputs(shader):
    """Find the editable constants, including the tint on imported images."""
    if not shader:
        return None, None
    sockets = []
    for name, kind, index in (("Base Color", "MIX_RGB", 2), ("Alpha", "MATH", 1)):
        socket = shader.inputs[name]
        if socket.is_linked:
            node = socket.links[0].from_node
            if node.type != kind or not node.get("mw_tint"):
                sockets.append(None)
                continue
            socket = node.inputs[index]
        sockets.append(None if socket.is_linked else socket)
    return sockets


def add_texture_controls(mat, shader):
    """Wrap a direct image connection, leaving custom networks intact."""
    base = shader.inputs["Base Color"]
    if not base.is_linked:
        return
    link = base.links[0]
    image = link.from_node
    if image.type != "TEX_IMAGE" or link.from_socket != image.outputs["Color"]:
        return
    tree = mat.node_tree
    tint = tree.nodes.new("ShaderNodeMixRGB")
    tint.label = "Hamsterball Diffuse"
    tint["mw_tint"] = True
    tint.location = (shader.location.x - 220, shader.location.y)
    tint.blend_type = "MULTIPLY"
    tint.inputs[0].default_value = 1
    tree.links.new(image.outputs["Color"], tint.inputs[1])
    tree.links.new(tint.outputs[0], base)
    alpha = shader.inputs["Alpha"]
    if alpha.is_linked and alpha.links[0].from_socket != image.outputs["Alpha"]:
        return
    opacity = tree.nodes.new("ShaderNodeMath")
    opacity.label = "Hamsterball Alpha"
    opacity["mw_tint"] = True
    opacity.location = (shader.location.x - 220, shader.location.y - 245)
    opacity.operation = "MULTIPLY"
    tree.links.new(image.outputs["Alpha"], opacity.inputs[0])
    tree.links.new(opacity.outputs[0], alpha)


def diffuse_value(mw):
    mat = mw.id_data
    viewport = tuple(mat.diffuse_color)
    color, alpha = diffuse_inputs(principled_shader(mat))
    if mw.is_property_set("synced_diffuse"):
        # Independent checks let the user edit just the viewport alpha or RGB.
        previous = tuple(mw.synced_diffuse)
    elif all(mw.is_property_set(k) for k in ("ambient", "power", "specular", "emissive")):
        # Older imports stored game RGBA in the viewport, leaving shader Alpha at 1.
        return viewport
    else:
        previous = tuple(mat.bl_rna.properties["diffuse_color"].default_array)
    rgb = color.default_value[:3] if color and viewport[:3] == previous[:3] else viewport[:3]
    a = alpha.default_value if alpha and viewport[3] == previous[3] else viewport[3]
    return (*rgb, a)


def set_diffuse(mw, rgba):
    mat = mw.id_data
    if not mat.use_nodes:
        mat.use_nodes = True
    shader = principled_shader(mat)
    if shader:
        add_texture_controls(mat, shader)
    color, alpha = diffuse_inputs(shader)
    if color:
        color.default_value = (*rgba[:3], 1.0)
    if alpha:
        alpha.default_value = rgba[3]
    mat.diffuse_color = rgba
    mw.synced_diffuse = mat.diffuse_color
    if bpy.app.version < (4, 2, 0) and (rgba[3] < 1 or (alpha and alpha.node != shader)):
        mat.blend_method = "HASHED"


@bpy.app.handlers.persistent
def sync_diffuse(scene, depsgraph):
    """Mirror native edits only on imported or explicitly edited game materials."""
    if not depsgraph.id_type_updated("MATERIAL"):
        return
    for update in depsgraph.updates:
        if not isinstance(update.id, bpy.types.Material):
            continue
        mat = update.id.original
        if mat.library or not mat.use_nodes:
            continue
        mw = mat.meshworld
        if not mw.is_property_set("synced_diffuse"):
            continue
        rgba = diffuse_value(mw)
        if rgba != tuple(mw.synced_diffuse):
            if tuple(mat.diffuse_color) != tuple(mw.synced_diffuse):
                set_diffuse(mw, rgba)
            else:
                mat.diffuse_color = rgba
                mw.synced_diffuse = mat.diffuse_color


def update_specular(mw, context):
    shader = principled_shader(mw.id_data)
    if not shader:
        return
    rgb = mw.specular[:3]
    peak = max(rgb)
    # Preview the highlight without converting a nonmetal surface into metal.
    level = shader.inputs["Specular IOR Level"]
    tint = shader.inputs["Specular Tint"]
    if not level.is_linked:
        level.default_value = min(peak, 1.0)
    if not tint.is_linked:
        tint.default_value = (*[v / peak if peak else 1.0 for v in rgb], 1.0)


def update_power(mw, context):
    shader = principled_shader(mw.id_data)
    if shader and not shader.inputs["Roughness"].is_linked:
        shader.inputs["Roughness"].default_value = (2.0 / (mw.power + 2.0)) ** 0.25


def emission_inputs(mat):
    """Find constant emission on the shader driving the active surface."""
    node = surface_shader(mat)
    if not node:
        return None
    if node.type == "BSDF_PRINCIPLED":
        color, strength = node.inputs["Emission Color"], node.inputs["Emission Strength"]
    elif node.type == "EMISSION":
        color, strength = node.inputs["Color"], node.inputs["Strength"]
    else:
        return None
    if color.is_linked or strength.is_linked:
        return None
    return color, strength


def emission_value(mw):
    """Read the same linear RGBA for the material panel and both exporters."""
    stored = tuple(mw.emissive)
    inputs = emission_inputs(mw.id_data)
    if not inputs:
        return stored
    color, strength = inputs
    rgb = tuple(color.default_value[:3])
    # Older imports used the brightest channel twice. Preserve the original
    # values for that setup, and for old panel edits on a dark shader.
    if not mw.emission_synced and any(stored[:3]):
        if not any(rgb) or (rgb == stored[:3] and strength.default_value == max(rgb)):
            return stored
    return tuple(c * strength.default_value for c in rgb) + (stored[3],)


def update_emission(mw, context):
    mat = mw.id_data
    inputs = emission_inputs(mat)
    if inputs:
        color, strength = inputs
        color.default_value = (*mw.emissive[:3], 1.0)
        strength.default_value = 1.0
        mw.emission_synced = True
    mat.update_tag()


def make_material(name, diffuse, ambient, specular, emissive, power, has_reflection, texture_path=None, texture_name=""):
    """Create a Blender material matching a MESHWORLD geom."""
    mat = bpy.data.materials.new(name=name or "Material")
    mat.use_nodes = True
    tree = mat.node_tree
    nodes = tree.nodes
    links = tree.links

    # Clear default nodes except Principled BSDF and output
    principled = None
    output = None
    for node in list(nodes):
        if node.type == "BSDF_PRINCIPLED":
            principled = node
        elif node.type == "OUTPUT_MATERIAL":
            output = node
        else:
            nodes.remove(node)

    if principled is None:
        principled = nodes.new("ShaderNodeBsdfPrincipled")
    if output is None:
        output = nodes.new("ShaderNodeOutputMaterial")

    principled.location = (0, 0)
    output.location = (300, 0)
    links.new(principled.outputs["BSDF"], output.inputs["Surface"])

    # Property callbacks also initialize the preview shader.
    mw = mat.meshworld
    mw.specular = specular
    mw.ambient = ambient
    mw.emissive = emissive
    mw.power = power
    mw.has_reflection = bool(has_reflection)
    if texture_name:
        mw.meshworld_texture = texture_name

    # Texture
    if texture_path and os.path.isfile(texture_path):
        try:
            img = bpy.data.images.load(texture_path, check_existing=True)
        except RuntimeError:
            img = None
    else:
        img = None
    if img:
        tex_image = nodes.new("ShaderNodeTexImage")
        tex_image.location = (-540, 0)
        # Checker/brick-style textures stay pixelated like in-game;
        # decals and everything else filter smooth.
        tex_image.interpolation = texture_interpolation(texture_name)
        tex_image.image = img
        links.new(tex_image.outputs["Color"], principled.inputs["Base Color"])

    set_diffuse(mw, diffuse)
    return mat


def color_image(mat):
    """Prefer the image feeding Base Color over unused or auxiliary maps."""
    shader = principled_shader(mat)
    if shader:
        pending = [link.from_node for link in shader.inputs["Base Color"].links]
        visited = set()
        while pending:
            node = pending.pop(0)
            if node in visited:
                continue
            visited.add(node)
            if node.type == "TEX_IMAGE" and node.image:
                return node.image
            pending.extend(link.from_node for socket in node.inputs for link in socket.links)
    # Support the original single-image workflow even without a shader link.
    images = [n.image for n in mat.node_tree.nodes if n.type == "TEX_IMAGE" and n.image]
    return images[0] if len(images) == 1 else None


def texture_export_info(mat):
    """Resolve the binary reference and copy source together, without transcoding."""
    mat = mat.original if mat else None
    mw = getattr(mat, "meshworld", None)
    name = mw.meshworld_texture if mw else ""
    source = None
    if mat and mat.use_nodes:
        image = color_image(mat)
        if image and image.filepath:
            source = bpy.path.abspath(image.filepath, library=image.library)
    name = os.path.basename(name or source or "")
    if not name:
        return None, None
    base, ext = os.path.splitext(name)
    source_ext = os.path.splitext(source)[1] if source else ""
    if source_ext and source_ext.lower() != ext.lower():
        return base + source_ext, source
    if ext:
        return name, source
    return base + (".bmp" if base in CHECKER_TEXTURES else ".png"), source


CHECKER_TEXTURES = {
    "BlueChecker", "BrightGreenChecker", "GreenChecker", "OrangeChecker",
    "PinkChecker", "PurpleChecker", "RedChecker",
}


def get_meshworld_material_data(mat):
    """Collect the Hamsterball material values for export."""
    if mat is None:
        return default_material_data()
    # Evaluated materials can lag behind edits to the custom panel.
    mat = mat.original
    name, source = texture_export_info(mat)
    mw = getattr(mat, "meshworld", None)
    if mw:
        return {
            "diffuse": diffuse_value(mw),
            "ambient": tuple(mw.ambient),
            "specular": tuple(mw.specular),
            "emissive": emission_value(mw),
            "power": mw.power,
            "has_reflection": 1 if mw.has_reflection else 0,
            "texture": name,
            "_texture_source": source,
        }

    # No custom props: derive from Principled BSDF
    principled = None
    if mat.use_nodes:
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                principled = node
                break

    if principled is None:
        return default_material_data(mat.diffuse_color)

    base = tuple(principled.inputs["Base Color"].default_value)
    metallic = principled.inputs["Metallic"].default_value
    roughness = principled.inputs["Roughness"].default_value
    spec = tuple([metallic] * 3 + [1.0])
    power = max(1.0, (1.0 - roughness) * 100.0)
    return {
        "diffuse": base,
        "ambient": base,
        "specular": spec,
        "emissive": (0.0, 0.0, 0.0, 1.0),
        "power": power,
        "has_reflection": 0,
        "texture": name,
        "_texture_source": source,
    }


def default_material_data(diffuse=(1.0, 1.0, 1.0, 1.0)):
    return {
        "diffuse": diffuse,
        "ambient": (0.9921, 0.9921, 0.9921, 1.0),
        "specular": (0.0, 0.0, 0.0, 1.0),
        "emissive": (0.0, 0.0, 0.0, 1.0),
        "power": 10.0,
        "has_reflection": 0,
        "texture": None,
    }
