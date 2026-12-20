# SPDX-License-Identifier: GPL-3.0-or-later
"""Native F-curves, handles and cross-property multi-layer paste."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import FrameProbe

from blender_ae import animation, canvas, commands, engine, keys, materials, model

p = FrameProbe("keys", 96, 64)
s = p.scene
s.render.fps = 30
c = bpy.context


def channel(row, tag="P"):
    return animation.channels(row)[tag]


def at(ch, t, i=0):
    return ch.fcurves(i)[0].evaluate(t)


def give(ch, values, axis=0):
    for t, v in values:
        ch.set(axis, v)
        ch.insert(t, axis)


a = engine.create(s, "SOLID", "源")
uid = a.name
x = channel(a)
give(x, [(4, 2), (14, 6), (44, -3), (50, 10)])
keys.property_click(s, uid, "P", False)
keys.adjacent(s, "equal")
assert len(canvas.key_selection) == 4
keys.highlight(s, {(uid, "P", 4)})
keys.adjacent(s, "following")
assert len(canvas.key_selection) == 3
keys.highlight(s, {(uid, "P", 50)})
keys.adjacent(s, "previous")
assert len(canvas.key_selection) == 3
fc = x.fcurves(0)[0]
for i, pt in enumerate(fc.keyframe_points):
    pt.interpolation = "BEZIER"
    pt.handle_left_type = pt.handle_right_type = "FREE"
    pt.handle_left = (pt.co.x - 1, pt.co.y - 0.5)
    pt.handle_right = (pt.co.x + 3.0, pt.co.y + 2)
fc.update()
before = np.array([at(x, t) for t in range(4, 45)])
keys.copy(s)
assert not keys.Retime(s, canvas.key_selection).apply(s, 6)
assert x.times() == [4, 14, 44, 50]
drag = keys.Retime(s, canvas.key_selection)
assert drag.drag(s, 44, -20, scale=True)
assert x.times() == [4, 9, 24, 50]
assert np.allclose([at(x, 4 + t / 2) for t in range(41)], before, atol=0.0001)
assert drag.drag(s, 4, 7, scale=True)
assert x.times() == [11, 19.25, 44, 50]
assert drag.apply(s)
assert x.times() == [4, 14, 44, 50]
assert np.allclose([at(x, t) for t in range(4, 45)], before, atol=0.0001)
keys.key_nudge(s, 1)
assert x.times() == [5, 15, 45, 50]
dest = engine.create(s, "SOLID", "粘贴")
target = dest.name
s.frame_set(10)
model.select(s, dest)
keys.paste(s)
x = channel(dest)
assert x.times() == [10, 20, 50] and not x.fcurves(1) and not x.fcurves(2)
assert np.allclose([at(x, t) for t in range(10, 51)], before, atol=0.0001)
assert canvas.key_selection == {(target, "P", k) for k in (10, 20, 50)}
s.frame_set(51)
keys.paste(s, reverse=True)
assert x.times() == [10, 20, 50, 51, 81, 91]
assert np.allclose([at(x, t) for t in range(51, 92)], before[::-1], atol=0.0001)
keys.property_click(s, target, "A", False)
s.frame_set(3)
keys.paste(s)
anchor = channel(dest, "A")
assert anchor.times() == [3, 13, 43] and not anchor.fcurves(2)
assert np.allclose([at(anchor, t) for t in range(3, 44)], before, atol=0.0001)
s.frame_set(70)
keys.highlight(s, {(target, "A", 3), (uid, "P", 45), (uid, "P", 50)})
keys.copy(s)
keys.paste(s)
assert channel(s.bae.layers[uid]).times() == [5, 15, 45, 50, 112, 117]
assert channel(dest, "A").times() == [3, 13, 43, 70]
print("multi", canvas.key_selection, flush=True)
commands._run(c, ("key_cut",))
assert not canvas.key_selection and anchor.times() == [3, 13, 43]
commands._run(c, ("key_reverse",))
assert anchor.times() == [3, 13, 43, 117]
# Corresponding effects are located by effect type, instance, and port.
a = s.bae.layers[uid]
for row in (a, dest):
    for _ in range(2):
        materials.add(row.obj, "INVERT")
tags = list(materials.controls(a.obj))
print([(k, ch.label) for k, ch in tags], flush=True)
tag, ch = tags[-1]
give(ch, [(1, 0.25), (25, 0.75)])
keys.property_click(s, uid, tag, False)
keys.copy(s)
canvas.key_selection.clear()
model.select(s, dest)
s.frame_set(0)
keys.paste(s)
assert list(materials.controls(dest.obj))[-1][1].times() == [0, 24]
assert not list(materials.controls(dest.obj))[0][1].times()
other = engine.new_scene(width=96, height=64, fps=60, duration=240)
dest2 = engine.create(other, "SOLID")
for _ in range(2):
    materials.add(dest2.obj, "INVERT")
other.frame_set(5)
keys.paste(other)
assert list(materials.controls(dest2.obj))[-1][1].times() == [5, 53]
p.finish("keys")
