# Hamsterball MESHWORLD Blender Add-on

Blender add-on for importing and exporting Hamsterball `.MESHWORLD` level files.

Full documentation: [HamsterMall Wiki — Blender Add-on](https://github.com/kkuhn317/HamsterMall/wiki/Blender-Addon)

## Features

- Import full MESHWORLD levels into Blender
- Export Blender scenes back to MESHWORLD format
- Native material panel for Hamsterball-specific values:
  - Specular color (full range, no glTF clamp)
  - Ambient color
  - Emissive color
  - Specular power
  - Reflection flag
  - Texture name
- Imports ref points, splines, and directional lights
- Exports geometry as triangle strips
- Writes textures to a `textures/` folder next to the MESHWORLD file
- Import/export Hamsterball `.MESH` prop models (ball, hamster, chomper...)

## Installation

1. Download `io_scene_meshworld.zip`
2. In Blender, go to **Edit → Preferences → Add-ons → Install...**
3. Select the ZIP file and click **Install Add-on**
4. Enable the add-on: **Import-Export: Hamsterball MESHWORLD**

## Usage

### Import

1. **File → Import → Hamsterball MESHWORLD (.meshworld)**
   (Optional: tick `Octree Hierarchy` to put each mesh node in its own collection)
2. Select a `.MESHWORLD` file
3. Optional: choose a custom texture directory
4. Click **Import MESHWORLD**

### Reference rotations

Version 1.0.2 fixes the axes and rotation order of REF empties. The three
angles in a MESHWORLD file correspond to Blender Y, Z and X in degrees.
The add-on uses ZXY Euler order and exports world orientation, including
parent rotations. Unchanged references retain their original finite angles.
Invalid angles such as the pitch of Expert Race's SAWBLADE2 default to zero.

Existing .blend files keep their saved transforms. Reimport the original
MESHWORLD to get corrected references before exporting an older project.

### Export

1. **File → Export → Hamsterball MESHWORLD (.meshworld)**
2. Choose the output location
3. Click **Export MESHWORLD**

### MESH models

1. **File → Import → Hamsterball MESH (.mesh)**, pick a `.MESH` file.
   Each model part becomes one object in a collection named after the file.
2. Edit, then select the objects and **File → Export → Hamsterball MESH (.mesh)**.
   Each selected mesh object becomes one model part.
3. Animation is file-per-frame: export one `.MESH` per pose
   (like the stock `Hamster-Trot1/2/3` files).

## Material editing

Select a mesh and open **Material Properties > Hamsterball Material**.
The panel shows the game values exported to both MESH and MESHWORLD.

**Emissive** adds color to the surface even in the dark. For a preview,
use Material Preview or Rendered shading. A glow halo is a separate effect.

- On a Principled BSDF or Emission shader connected directly to Material Output,
  the exported RGB is the linear emission color multiplied by strength.
  For example, a red value of 0.5 at strength 4 exports as 2.
- Editing Emissive in the panel sets the shader color and resets strength
  to 1. The panel's alpha is preserved independently.
- If color or strength is linked, or the surface uses a more complex shader,
  set Emissive in the panel for export. The add-on leaves those nodes alone.
  Game materials store a constant emissive color.
- For older imports with incorrect preview brightness, reapply the panel
  color or reimport the original file to refresh the shader.

## Scene settings

Open the **Scene Properties** tab and scroll to **Hamsterball Scene** to edit background color, ambient color, and root bounding box.

## Notes

- Tick `Octree Hierarchy` on import to keep each mesh node in its own collection.
- Ref points are imported as empties with custom object properties.
- Splines are imported as curve objects.
- Lights are imported as Sun lights.

## New level checklist

1. Model your geometry (any meshes; triangulated automatically on export).
2. `N` panel → Hamsterball tab: add a ref point named `START...`
   (the game spawns the ball here), plus any splines and lights.
3. Scene Properties → Hamsterball Scene: background and ambient colors.
4. **File → Export → Hamsterball MESHWORLD**. Root bounds are computed
   from your geometry automatically.
5. The exporter warns you if there is no geometry or no `REF:START` point.
