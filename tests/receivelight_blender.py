# SPDX-License-Identifier: GPL-3.0-or-later
"""Toggle lighting independently on two 3D layers sharing one material."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe

from blender_ae import engine, layerfx, materials

probe = FrameProbe("receivelight", 128, 88, 4)
s = probe.scene
rgb = (0.22, 0.46, 0.67)
probe.row = engine.create(s, "CUBE", color=(*rgb, 1))
obj = probe.row.obj
mat = obj.active_material
tree = mat.node_tree
surface = tree.nodes["BA.Surface"]
surface.inputs["Roughness"].default_value = 0.63
other = engine.create(s, "CUBE", color=(*rgb, 1))
other.obj.active_material = mat
other.obj.location.x = 3
other_uid = other.name
solid = engine.create(s, "SOLID", color=(*rgb, 1), size=(1.5, 1.5))
solid.obj.location.x = -3
solid_uid = solid.name
assert materials.accepts_lights(solid) is None
light = engine.create(s, "LIGHT").obj.data
light.energy = 700
assert materials.accepts_lights(probe.row) is True and "BA.Lighting" not in tree.nodes


def sample():
    frame = probe.render()
    return np.stack([frame[41:47, x - 3 : x + 3].mean(axis=(0, 1)) for x in (26, 64, 106)])


lit = sample()
materials.set_accepts_lights(probe.row, False)
assert materials.accepts_lights(probe.row) is False
assert materials.accepts_lights(s.bae.layers[other_uid]) is True
flat = sample()
light.energy = 0
dark = sample()
print("CHECK EEVEE", lit, flat, dark, flush=True)
assert np.allclose(flat[0], flat[1], atol=0.005)
assert np.allclose(flat[:2], dark[:2], atol=0.005)
assert np.allclose(lit[2], flat[2], atol=0.005)
assert np.max(np.abs(flat[2] - dark[2])) > 0.05
light.energy = 700
count = len(tree.nodes)
assert bpy.ops.bae.dialog(
    kind="layer_settings",
    uid=probe.row.name,
    title=probe.row.title,
    color=rgb,
    start=probe.row.first,
    end=probe.row.end,
    accept_lights=True,
) == {"FINISHED"}
assert materials.accepts_lights(probe.row) and np.allclose(sample(), lit, atol=0.005)
assert tree.nodes["BA.Surface"] == surface and np.isclose(surface.inputs["Roughness"].default_value, 0.63)
materials.set_accepts_lights(probe.row, False)
assert len(tree.nodes) == count and obj.visible_shadow
materials.add(obj, "INVERT")
assert np.allclose(sample()[1, :3], 1 - np.array(rgb), atol=0.005)
probe.clear()
assert np.allclose(sample()[1], flat[1], atol=0.005)
shadow = layerfx.add_shadow(obj, "SHADOW")
assert tree.nodes["BA.Unlit"].inputs[0].links[0].from_node == tree.nodes["BA.ShadowTint"]
obj.modifiers.remove(shadow)
layerfx.shadow_material(obj)
assert tree.nodes["BA.Unlit"].inputs[0].links[0].from_node == tree.nodes["BA.Info"]
obj.color[3] = 0
assert sample()[1, 3] < 0.005
obj.color[3] = 1

path = str(WORK / "受灯光影响.blend")
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
s = probe.scene = bpy.context.scene
assert not materials.accepts_lights(probe.row) and materials.accepts_lights(s.bae.layers[other_uid])
assert np.allclose(sample(), flat, atol=0.005)

# In Cycles the visible flat color must not illuminate a nearby receiver.
s.render.engine = "CYCLES"
s.cycles.samples = 8
s.cycles.use_denoising = False
s.bae.layers[solid_uid].obj.location.x = -100
floor = s.bae.layers[other_uid].obj
floor.location = (0, 0, -2.15)
floor.scale = (6, 6, 1)
next(r for r in s.bae.layers if r.kind == "LIGHT").obj.data.energy = 0
direct = probe.render()
materials.set_accepts_lights(probe.row, True)
normal = probe.render()
assert np.allclose(direct[44, 64, :3], rgb, atol=0.005) and normal[44, 64, :3].max() < 0.1
assert np.abs(direct[39:49, 81:88] - normal[39:49, 81:88]).mean() < 0.005

materials.set_accepts_lights(probe.row, False)
copy = engine.duplicate(s, probe.row)
assert materials.accepts_lights(copy) is False
materials.set_accepts_lights(copy, True)
assert materials.accepts_lights(copy) and not materials.accepts_lights(probe.row)
for form in ("SPHERE", "CONE", "CYLINDER", "TORUS", "GEOMETRY"):
    row = engine.create(s, form)
    assert materials.accepts_lights(row) is True
    materials.set_accepts_lights(row, False)
    assert materials.accepts_lights(row) is False
row.obj.active_material = bpy.data.materials.new("自定义材质")
assert materials.accepts_lights(row) is None

# Refuse to displace a custom shader in a Blender AE material.
row = engine.create(s, "CUBE")
tree = materials.surface_tree(row.obj)
custom = tree.nodes.new("ShaderNodeEmission")
target = tree.nodes["BA.Opacity"].inputs[2]
tree.links.new(custom.outputs[0], target)
try:
    materials.set_accepts_lights(row, False)
except ValueError:
    assert target.links[0].from_node == custom and "BA.Lighting" not in tree.nodes
else:
    raise AssertionError("不应覆盖手工接入的着色器")
probe.finish("receivelight")
