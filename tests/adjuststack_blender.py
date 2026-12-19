# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure adjustment scope at the playhead, after reordering and under animated masks."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frame_probe import FrameProbe

from blender_ae import (
    adjustment,
    animation,
    deform,
    engine,
    layer_stack,
    materials,
    paths,
)

p = FrameProbe("adjuststack", 160, 100, 4)
s = p.scene
a = np.array([0.1, 0.65, 0.75])
b = np.array([0.5, 0.75, 0.33])
low = engine.create(s, "SOLID", "背景", size=(16, 12), color=(*a, 1.0)).obj
high = engine.create(s, "SOLID", "内容", size=(3, 2), color=(*b, 1.0)).obj
r = engine.create(s, "ADJUST")
uid = r.name
materials.add(r.obj, "INVERT")
rows = s.bae.layers


def move(i):
    rows.move(rows.find(uid), i)
    engine.refresh(s)


def near(t, left, center, right):
    v = p.render(t)[50, [25, 80, 135]]
    print("scope", rows.find(uid), t, np.round(v, 3), flush=True)
    assert np.allclose(v[:, 3], 1, atol=0.01), v
    assert np.allclose(v[:, :3], [left, center, right], atol=0.02), (v, left, center, right)


near(0, 1 - a, 1 - b, 1 - a)
move(1)
near(0, 1 - a, b, 1 - a)
assert layer_stack.current(s)
high.location.z = -1.25
near(2, 1 - a, b, 1 - a)
high.location.z = 0
move(2)
near(0, a, b, a)
move(0)
near(0, 1 - a, 1 - b, 1 - a)
assert not layer_stack.current(s)
r = rows[uid]
r.obj.scale.x = 0.5
engine.refresh(s)
near(2, a, 1 - b, a)
r.obj.color[3] = 0.4
near(2, a, 0.6 * b + 0.4 * (1 - b), a)
r.obj.color[3] = 1.0
r.obj.scale.x = 1.0
w, h = deform.bounds(r.obj)
mask = deform.mask(
    r, [(-w * 0.5, h * 0.5), (-w * 0.5, -h * 0.5), (-0.1 * w, -h * 0.5), (-0.1 * w, h * 0.5)]
)
engine.refresh(s)
near(0, 1 - a, b, a)
ch = animation.channels(r)["P"]
ch.insert(0)
ch.set(0, 0.6 * w)
ch.insert(20)
near(20, a, b, 1 - a)
near(0, 1 - a, b, a)
paths.remove(r)
near(20, a, b, 1 - a)
r.obj.location.x = 0
ch.disable()
engine.refresh(s)
near(0, 1 - a, 1 - b, 1 - a)
# Reverse the order of two noncommuting adjustments at the top.
second = engine.create(s, "ADJUST")
other = second.name
materials.add(second.obj, "EXPOSURE").inputs["曝光度"].default_value = -1
near(5, (1 - a) / 2, (1 - b) / 2, (1 - a) / 2)
move(0)
near(5, 1 - a / 2, 1 - b / 2, 1 - a / 2)
move(2)
test = adjustment.tree(rows[uid].obj).name
engine.delete(s, rows[uid])
engine.delete(s, rows[other])
import bpy

assert test not in bpy.data.node_groups
assert len(s.view_layers) == 1 and not s.compositor_effects[:]
near(0, a, b, a)
from blender_ae import compositions
from blender_ae.timing import Span

# An inner adjustment uses the clock of this occurrence even if another
# occurrence of the same source has a different stretch.
s.frame_set(0)
r = engine.create(s, "ADJUST")
n = materials.add(r.obj, "INVERT")
control = next(materials.fx_controls(n))[1]
control.set(0, 0)
control.insert(0)
control.set(0, 1)
control.insert(10)
for layer in rows:
    layer.selected = layer.kind != "CAMERA"
outer = compositions.nest(s, "嵌套调整")
assert outer.kind == "COMP"
assert all(not e.node_group.get("bae_adjust") for e in s.compositor_effects)
inside = outer.source
assert inside.compositor_effects[0].node_group.get("bae_adjust")
near(0, a, b, a)
near(10, 1 - a, 1 - b, 1 - a)
engine.change_span(s, outer, Span.read(outer).retime(200))
near(20, 1 - a, 1 - b, 1 - a)
near(10, [0.5] * 3, [0.5] * 3, [0.5] * 3)
id_first = outer.name
clone = engine.duplicate(s, outer)
engine.change_span(s, clone, Span.read(clone).retime(100))
rows[id_first].enabled = False
engine.refresh(s)
near(10, 1 - a, 1 - b, 1 - a)
engine.delete(s, clone)
rows[id_first].enabled = True
engine.refresh(s)
near(10, [0.5] * 3, [0.5] * 3, [0.5] * 3)
engine.delete(s, rows[id_first])
assert not layer_stack.current(s)
assert not any(t.get("bae_adjust") and t.get("bae_instance") for t in bpy.data.node_groups)
p.finish("adjuststack")
