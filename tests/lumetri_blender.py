# SPDX-License-Identifier: GPL-3.0-or-later
"""Selective grading on a textured layer with animated control points."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe

from blender_ae import (
    curve_files,
    fx_clip,
    materials,
    timeline,
    tonality,
)
from blender_ae import curve_motion as cm
from blender_ae import lumetri_curves as lm

p = FrameProbe("lumetri", 120, 68, 3)
s = p.scene
data = np.array(
    [[0.16, 0.64, 0.16], [0.64, 0.10, 0.13], [0.17, 0.12, 0.70], [0.25, 0.25, 0.25]], np.float32
)
tints = data[(p.x * 4).astype(int)]
row = p.image(*tints.transpose(2, 0, 1))
base = p.render()
n = p.add("E06.26")
t = n.node_tree


def colors(a):
    return a[32, 15::30, :3].round(3)


def show(a, caption):
    print(caption, colors(a).tolist(), np.abs(base - a).mean(), flush=True)


neutral = p.render()
show(neutral, "neutral")
assert abs(base - neutral).mean() < 0.004
for index in range(5, 10):
    m, c = tonality.curve(t, index)
    lm.add_sample(n, index, data[0], 0)
    j = cm.active(n, index)
    print(index, j, cm.snapshot(t, index), flush=True)
    assert len(c.points) == 5
    pos = c.points[j].location.x
    cm.move(t, index, j, pos, 5 / 6 if index == 6 else 0.04)
    b = p.render()
    show(b, tonality.SELECTIVE[index - 5])
    assert abs(b[32, 15, :3] - base[32, 15, :3]).max() > 0.23
    if index in (5, 6, 7):
        assert abs(b[32, 45:] - base[32, 45:]).max() < 0.025
    lm.action(n, "select_reset", index, -1, 0)
    assert abs(neutral - p.render()).mean() < 0.004
lm.add_sample(n, 5, data[0], 0)
lm.add_sample(n, 5, data[1], 0)
assert len(cm.snapshot(t, 5)) == 8
j = cm.active(n, 5)
cm.keys(t, 5, 0)
ch = cm.Point(t, 5, j)
ch.set(1, 0)
ch.insert(40, 1)
print("ANIMATED", j, ch.times(), flush=True)
for frame in [0, 40, 20, 40]:
    result = p.render(frame)
    show(result, "key at " + str(frame))
    assert abs(ch.values()[1] - (50 - 1.25 * frame)) < 0.05
    assert abs(result[32, 45, 1] - base[32, 45, 1] - 0.54 * (frame / 40)) < 0.03
    assert abs(result[32, 15] - base[32, 15]).max() < 0.02
row.expanded = "U"
assert cm.tag(n, 5, j) in dict(timeline.property_rows(row))
assert not materials.edited(n)
fx_clip.reset(n, row.obj)
assert abs(neutral - p.render()).mean() < 0.004
assert not list(cm.curves(t, 5))
print("SELECTIVE PASS", flush=True)
lm.add_sample(n, 6, data[0], 0)
cm.move(t, 6, cm.active(n, 6), lm.center(data[0], 6), 0.8)
cm.insert(t, 0, 0.4, 0.58, 0)
file = WORK / "grade.acv"
curve_files.save(t, str(file))
device = curve_files.decode(file.read_bytes())
assert len(device[0]) == 3
cm.remove(t, 0, 1)
curve_files.load(n, str(file), 0)
assert len(cm.snapshot(t, 0)) == 3 and len(cm.snapshot(t, 6)) == 5
p.finish("LUMETRI")
