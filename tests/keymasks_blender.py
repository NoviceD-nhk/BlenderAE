# SPDX-License-Identifier: GPL-3.0-or-later
"""Isolated adjustment pass carries keyed Keylight masks and a separate layer gate."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe

from blender_ae import (
    adjust_masks,
    adjustment,
    animation,
    catalog,
    engine,
    fx_clip,
    materials,
    paths,
)

p = FrameProbe("keymasks", 160, 100, 3)
p.image(0, 1, 0)
s = p.scene
r = engine.create(s, "ADJUST")
uid = r.name


def add(r, a, b):
    n = p.fx = catalog.apply(s, r, "E11.08")
    p.params(屏幕颜色=(0, 1, 0, 1), 视图=6)
    choices = {ch.label: ch for _, ch in materials.controls(r.obj)}
    assert "内部蒙版" in choices and "外部蒙版" in choices
    if a:
        choices["内部蒙版"].set(0, a + 1)
    if b:
        choices["外部蒙版"].set(0, b + 1)
    engine.refresh(s)
    return n


def rectangle(r, x):
    m = paths.append(r, [(x - 1, -1.5), (x + 1, -1.5), (x + 1, 1.5), (x - 1, 1.5)])
    paths.socket(m, paths.selected(m), "模式").default_value = 1
    return m


def test(view, expected, frame=0, **params):
    a = p.render(frame, 视图=view, **params)
    row = a[50, [12, 48, 80, 112, 148]]
    print("key", view, frame, row[:, 0].round(3), flush=True)
    assert np.allclose(row[:, 0], expected, atol=0.015), row
    return a


zero = (0, 0, 0, 0, 0)
left = (0, 1, 0, 0, 0)
right = (0, 0, 0, 1, 0)
center = (0, 0, 1, 0, 0)
n = add(r, None, None)
rectangle(r, -2)
m = rectangle(r, 2)
for i, (_, ch) in enumerate(paths.controls(r.obj, n)):
    ch.set(0, 2 + i)
engine.refresh(s)
assert not materials.edited(n)
test(6, left)
test(7, right)
test(8, left)
a = test(11, zero)
assert np.allclose(a[50, 48], [0, 1, 0, 1], atol=0.02)
a = test(6, left, 内部蒙版柔和度=8)
assert 0.1 < a[50, 32, 0] < 0.9
test(6, (1, 0, 1, 1, 1), 内部蒙版反转=True, 内部蒙版柔和度=0)
test(8, (1, 0, 1, 0, 1))
n.inputs["内部蒙版反转"].default_value = False
r.obj.location.x = 2
engine.refresh(s)
test(6, center)
r.obj.location.x = 0
for j in range(4):
    ch = animation.resolve(r, "mask:" + str(j))
    ch.insert(0)
    ch.set(0, ch.values()[0] + 2)
    ch.insert(12)
test(6, center, 12)
test(6, left, 0)
# Moving the layer and moving the mask independently must not affect
# selection of the second mask.
test(7, right, 12)
test(6, left, 0)
rectangle(r, -0.65)
rectangle(r, 0.65)
other = add(r, 3, 4)
a = p.render(0, 视图=6)
assert np.allclose(a[50, [12, 66, 94, 148], 0], [0, 1, 0, 0], atol=0.01)
a = p.render(0, 视图=7)
assert np.allclose(a[50, [12, 66, 94, 148], 0], [0, 0, 1, 0], atol=0.01)
t = adjustment.tree(r.obj)
assert t.animation_data and len(t.animation_data.drivers) > 24
clone = engine.duplicate(s, r)
own = clone.obj.active_material
for fc in adjustment.tree(clone.obj).animation_data.drivers:
    for var in fc.driver.variables:
        for target in var.targets:
            if target.id_type == "MATERIAL":
                assert target.id == own
engine.delete(s, clone)
r = s.bae.layers[uid]
materials.change(r.obj, other["bae_fx"], "delete")
p.fx = n
engine.refresh(s)
print("DRIVERS", len(t.animation_data.drivers), flush=True)
assert len(t.animation_data.drivers) == 1
test(6, left)
blend = WORK / "keymasks.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend))
bpy.ops.wm.open_mainfile(filepath=str(blend))
s = p.scene = bpy.context.scene
r = s.bae.layers[uid]
n = p.fx = materials.effects(r.obj)[0]
test(6, center, 12)
assert fx_clip.reset(n)
materials.rewire(r.obj, [n])
engine.refresh(s)
assert not adjustment.tree(r.obj).get(adjust_masks.TAG)
test(6, zero)
p.finish("keymasks")
