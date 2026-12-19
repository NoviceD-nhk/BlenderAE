# SPDX-License-Identifier: GPL-3.0-or-later
"""A collapsed 3D group follows its parent camera but contains its filters and adjustments."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import FrameProbe

from blender_ae import (
    animation,
    collapsed,
    compositions,
    deform,
    engine,
    flat,
    layer_stack,
    materials,
    paths,
    projected,
)

p = FrameProbe("collapsed", 144, 80, 5)
s = p.scene
s.eevee.taa_render_samples = 4
light = engine.create(s, "LIGHT").obj
cube = engine.create(s, "CUBE", "三维内容", color=(0.8, 0.3, 0.1, 1)).obj
cube.rotation_euler = (0.4, 0.2, 0.3)
row = compositions.nest(s, "共享物体")
row.obj.rotation_euler = (0.2, 0.45, 0.5)
row.obj.location = (1.5, 0.0, 0.4)
s.camera.location = (0.28, 1, 10)
s.camera.rotation_euler = (0.12, -0.08, 0.09)
s.camera.data.lens = 39.0
s.camera.data.shift_x = 0.05


def compare(base):
    pic = p.render()
    delta = np.abs(base - pic)
    assert delta[..., 3].mean() < 0.004 and delta.mean() < 0.009, (delta.mean(), delta[..., 3].mean())


base = p.render()
assert row.kind == "COMP" and not row.stage
fx = materials.add(row.obj, "INVERT")
fx.inputs["强度"].default_value = 0.0
engine.refresh(s)
assert row.stage and row.kind == "COMP" and collapsed.modifier(row.obj)
compare(base)
fx.inputs["强度"].default_value = 1.0
inv = p.render()
assert abs(inv[..., 3] - base[..., 3]).mean() < 0.004 and abs(inv - base).mean() > 0.01
fx.inputs["强度"].default_value = 0.0
s.camera.location.x = 1.3
row.obj.location.x = 0.0
moved = p.render()
assert abs(moved[..., 3] - base[..., 3]).mean() > 0.1
light.data.energy = 20.0
darker = p.render()
assert darker[..., 0].sum() < moved[..., 0].sum() * 0.55
materials.change(row.obj, fx["bae_fx"], "delete")
engine.refresh(s)
assert not row.stage and not collapsed.modifier(row.obj)
compare(darker)
n = deform.mask(row, [(-4, -2), (0, -2), (0, 2), (-4, 2)])
engine.refresh(s)
masked = p.render()
assert 0.2 < masked[..., 3].sum() / darker[..., 3].sum() < 0.7
paths.socket(n, 0, "模式").default_value = 1
engine.refresh(s)
assert not row.stage
compare(darker)
deform.remove(row, "ALL_MASKS")
pin = deform.add_pin(row, (-2, -1), 0)
engine.refresh(s)
ch = animation.channels(row)[pin]
ch.set(0, 0.0)
ch.insert(15)
before = p.render(0)
after = p.render(15)
assert abs(before[..., 3] - after[..., 3]).mean() > 0.06
flat.toggle(s, row)
assert row.kind == "FLAT" and row.stage and not collapsed.modifier(row.obj)
deform.remove(row, "PIN")
engine.delete(s, row)
assert not any(ob.get(collapsed.SOURCE) for ob in bpy.data.objects)
assert not any(t.get(collapsed.FRAME) or t.get(projected.COORD) for t in bpy.data.node_groups)
print("OK collapsed camera, lighting, closed mask, pins and effects", flush=True)

s.camera.location = (0.0, 0.0, 10.0)
s.camera.rotation_euler = (0.0, 0.0, 0.0)
s.camera.data.lens = 36.0
s.camera.data.shift_x = 0.0
s.frame_set(0)
front = (0.15, 0.6, 0.8)
base = (0.45, 0.33, 0.27)
background = engine.create(s, "SOLID", "下方", color=(*base, 1)).obj
child = engine.create(s, "SOLID", "组内", size=(4, 2), color=(*front, 1)).name
adjust = engine.create(s, "ADJUST")
materials.add(adjust.obj, "INVERT")
s.bae.layers[child].selected = True
r = compositions.nest(s, "内层调整")
assert r.kind == "COMP" and r.stage


def sample(a, b):
    pair = p.render()[40, [72, 18], :3]
    assert np.allclose(pair, [a, b], atol=0.015), pair


sample(1.0 - np.array(front), base)
r.obj.color[3] = 0.5
sample((1.0 - np.array(front) + base) * 0.5, base)
# Even when the background is closer in 3D it must stay below this group.
background.location.z = 2.0
r.obj.color[3] = 1.0
sample(1.0 - np.array(front), base)
engine.delete(s, r)
assert not layer_stack.current(s)
p.finish("collapsed")
