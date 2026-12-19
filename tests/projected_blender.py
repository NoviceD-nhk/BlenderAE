# SPDX-License-Identifier: GPL-3.0-or-later
"""An independent precomp with geometry is an editable layer, including in a fresh .blend."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe

from blender_ae import (
    animation,
    blending,
    catalog,
    compositions,
    deform,
    engine,
    flat,
    layer_stack,
    materials,
    projected,
)
from blender_ae.timing import Span


def compare(before, after):
    delta = abs(before - after)
    assert delta.mean() < 0.008 and delta[..., 3].mean() < 0.004, (delta.mean(), delta[..., 3].mean())


def center(pic):
    y, x = np.nonzero(pic[..., 3] > 0.3)
    return x.mean(), y.mean()


p = FrameProbe("projected", 144, 80, 6)
s = p.scene
cube = engine.create(s, "CUBE", "模型", color=(0.95, 0.27, 0.03, 1)).obj
cube.rotation_euler = (0.55, 0.16, 0.26)
for f, x in ((0, -2), (40, 2)):
    cube.location.x = x
    cube.keyframe_insert("location", index=0, frame=f)
label = engine.create(s, "TEXT", text="3D", color=(0.1, 0.97, 0.91, 1)).obj
label.location = (0, -1.55, 0.35)
engine.create(s, "LIGHT")
for layer in s.bae.layers:
    layer.selected = layer.kind != "CAMERA"
start = p.render(0)
mid = p.render(20)
a = compositions.nest(s, "产品")
aid = a.name
assert a.kind == "COMP"
compare(start, p.render(0))
flat.toggle(s, a)
assert a.stage and a.kind == "FLAT" and projected.image(a.obj) and a.stage.camera.data != s.camera.data
compare(start, p.render(0))
compare(mid, p.render(20))
a.obj.scale = (0.5, 0.5, 0.5)
a.obj.location.x = 2
a.obj.color[3] = 0.6
scaled = p.render(20)
assert abs(center(scaled)[0] - 101) < 2 and abs(scaled[..., 3].max() - 0.6) < 0.01
assert 0.14 < scaled[..., 3].sum() / mid[..., 3].sum() < 0.17
a.obj.scale = (1, 1, 1)
a.obj.location.x = 0
a.obj.color[3] = 1
engine.change_span(s, a, Span.read(a).retime(200))
compare(mid, p.render(40))
b = engine.duplicate(s, a)
bid = b.name
a = s.bae.layers[aid]
assert b.stage != a.stage and b.source == a.source and projected.image(b.obj) != projected.image(a.obj)
engine.change_span(s, b, Span.read(b).retime(100))
b.obj.location.x = 2.0
a.obj.location.x = -2.0
two = p.render(20)
assert np.max(two[:, 102:, 3]) > 0.9 and np.max(two[:, :36, 3]) > 0.9
path = str(WORK / "projected.blend")
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
s = p.scene = bpy.context.scene
compare(two, p.render(20))
engine.delete(s, s.bae.layers[bid])
a = s.bae.layers[aid]
a.obj.location.x = 0
pin = deform.add_pin(a, (0, 0), 0)
move = animation.channels(a)[pin]
move.set(1, 1.0)
move.insert(40)
assert center(p.render(40))[1] > center(mid)[1] + 11
deform.remove(a, "PIN")
compare(mid, p.render(40))
flat.toggle(s, a)
assert not a.stage and a.kind == "COMP"
compare(mid, p.render(40))
engine.delete(s, a)
assert not layer_stack.current(s)
assert not any(v.get(projected.TAG) for group in (bpy.data.scenes, bpy.data.images) for v in group)
assert not any(g.get(projected.COORD) for g in bpy.data.node_groups)
print("OK model, text, light, pins and independently timed copies", flush=True)

# A nested camera can move independently. The master still has its own eye.
s.frame_set(0)
base = np.array((0.1, 0.3, 0.8))
top = np.array((0.45, 0.9, 0.65))
engine.create(s, "SOLID", "底层", size=(6, 3), color=(*base, 1))
hi = engine.create(s, "SOLID", "前景", size=(2, 2), color=(*top, 1))
hi.obj.location.z = 0.15
blending.set_blend(hi.obj, "MULTIPLY")
adj = engine.create(s, "ADJUST")
materials.add(adj.obj, "INVERT")
eye = engine.create(s, "CAMERA", "镜头")
eye_id = eye.name
for f, x in ((0, 0.0), (20, 1.8)):
    eye.obj.location.x = x
    eye.obj.keyframe_insert("location", index=0, frame=f)
for r in s.bae.layers:
    r.selected = r.kind != "CAMERA" or r.name == eye_id
row = compositions.nest(s, "带摄像机的合成")
assert row.kind == "FLAT" and row.stage and s.camera and s.camera in s.objects[:]


def color(f, expected):
    v = p.render(f)[40, 72, :3]
    assert np.allclose(v, expected, atol=0.01), (f, v, expected)


color(0, 1 - base * top)
color(20, 1 - base)
engine.change_span(s, row, Span.read(row).retime(200))
color(20, 1 - base * top)
color(40, 1 - base)

fx = materials.add(row.obj, "INVERT")
engine.refresh(s)
color(0, base * top)
control = next(materials.fx_controls(fx))[1]
for f, v in ((0, 1.0), (20, 0.0)):
    control.set(0, v)
    control.insert(f)
color(10, np.full(3, 0.5))
color(20, 1 - base * top)
materials.change(row.obj, fx["bae_fx"], "delete")
deform.mask(row, [(-3, -2), (0, -2), (0, 2), (-3, 2)])
fx = catalog.apply(s, row, "E15.08")
engine.refresh(s)
fx.inputs["方向"].default_value = 90
fx.inputs["距离"].default_value = 16
fx.inputs["柔和度"].default_value = 0
fx.inputs["不透明度"].default_value = 65
pic = p.render(0)
print("shadow", np.round(pic[40, 68:96:4], 3), flush=True)
assert pic[40, 66, 3] > 0.98 and abs(pic[40, 82, 3] - 0.65) < 0.03 and pic[40, 94, 3] < 0.01
assert np.max(pic[40, 82, :3]) < 0.01
fx.inputs["仅阴影"].default_value = True
isolated = p.render(0)
assert isolated[..., 3].max() < 0.69 and isolated[..., 3].max() > 0.61
engine.delete(s, row)
assert not layer_stack.current(s)
p.finish("projected")
