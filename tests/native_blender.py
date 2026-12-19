# SPDX-License-Identifier: GPL-3.0-or-later
"""Use an already modeled object, preserving its material and collection links."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe

from blender_ae import blending, engine, layer_stack

p = FrameProbe("native", 112, 72, 3)
s = p.scene
bottom = np.array([0.46, 0.27, 0.92])
top = np.array([0.51, 0.81, 0.24])
engine.create(s, "SOLID", size=(11, 8), color=(*bottom, 1))
# A regular Blender mesh in two collections, one shared with another scene.
branch = bpy.data.collections.new("产品")
other = bpy.data.collections.new("另一集合")
s.collection.children.link(branch)
s.collection.children.link(other)
remote = bpy.data.scenes.new("未使用插件的场景")
remote.collection.children.link(other)
cube = bpy.data.objects.new("现有立方体", engine.solid_mesh("产品网格", "CUBE"))
branch.objects.link(cube)
other.objects.link(cube)
cube.location.z = 1
cube.modifiers.new("倒角", "BEVEL").width = 0.11
mat = bpy.data.materials.new("原生材质")
if not mat.node_tree:
    mat.use_nodes = True
t = mat.node_tree
out = next(n for n in t.nodes if n.type == "OUTPUT_MATERIAL")
color = t.nodes.new("ShaderNodeEmission")
color.inputs[0].default_value = (*top, 1.0)
t.links.new(color.outputs[0], out.inputs[0])
cube.data.materials.append(mat)
source_nodes = list(t.nodes)
lum = bpy.data.objects.new("原生灯光", bpy.data.lights.new("灯光", "AREA"))
branch.objects.link(lum)
engine.adopt(s, [cube, lum])
row = next(r for r in s.bae.layers if r.obj == cube)
uid = row.name
s.bae.layers.move(s.bae.layers.find(uid), 0)


def near(expected):
    value = p.render()[36, 56]
    print("native", value, flush=True)
    assert np.allclose(value[:3], expected, atol=0.014) and value[3] > 0.99, (value, expected)


near(top)
blending.set_blend(cube, "MULTIPLY")
near(bottom * top)
assert cube.name in other.objects and cube.name in branch.objects and cube.name in remote.objects
assert list(t.nodes) == source_nodes and cube.active_material == mat and len(cube.modifiers) == 1
assert all(lum.name in v.objects for v in layer_stack.layers(s).values())
blending.set_blend(cube, "SCREEN")
near(top + bottom - top * bottom)
blending.set_blend(cube, "NORMAL")
near(top)
assert set(cube.users_collection) == {branch, other} and set(lum.users_collection) == {branch}
assert not s.bae.pass_links[:]
# A top-level object needs its one direct root link restored even after reload.
s.collection.objects.link(cube)
branch.objects.unlink(cube)
other.objects.unlink(cube)
blending.set_blend(cube, "DIFFERENCE")
near(abs(bottom - top))
save = str(WORK / "场景集合.blend")
bpy.ops.wm.save_as_mainfile(filepath=save)
bpy.ops.wm.open_mainfile(filepath=save)
s = p.scene = bpy.context.scene
cube = s.bae.layers[uid].obj
near(abs(bottom - top))
engine.delete(s, s.bae.layers[uid])
assert not s.bae.pass_links[:] and set(cube.users_collection) == {s.collection}
assert len(cube.modifiers) == 1 and cube.active_material.name == "原生材质"
near(top)
assert not layer_stack.current(s)
p.finish("native")
