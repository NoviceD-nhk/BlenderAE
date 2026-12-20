# SPDX-License-Identifier: GPL-3.0-or-later
"""Big-endian file fixtures, native animation and actual EEVEE outputs."""

import sys
from pathlib import Path
from struct import pack

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe

from blender_ae import (
    animation,
    catalog,
    compositions,
    engine,
    flat,
    fx_mix,
    materials,
    model,
    tonality,
    tone_scope,
)
from blender_ae import color_tables as ct
from blender_ae import curve_files as cf
from blender_ae import curve_motion as cm
from blender_ae.timing import Span

p = FrameProbe("curves_eval", 96, 64, 2)
s = p.scene
r = p.image(0.5, 0.5, 0.5)
n = p.add("E06.18")
t = n.node_tree
file = WORK / "test_curve.acv"
file2 = WORK / "test_curve.amp"


def act(file, saving=False):
    assert "FINISHED" in bpy.ops.bae.curve_file(
        uid=r.name, fx=n["bae_fx"], filepath=str(file), saving=saving
    )


def check(actual, expected, tol=0.01):
    assert np.allclose(actual, expected, atol=tol), (actual, expected)


# Composite V4 and a V1 bitmap with just green and Alpha.
file.write_bytes(pack(">9H", 4, 1, 3, 0, 0, 195, 120, 255, 255))
act(file)
check(cm.snapshot(t, 0)[1][:2], (120 / 255, 195 / 255))
act(file, True)
assert file.read_bytes()[:18] == pack(">9H", 4, 4, 3, 0, 0, 195, 120, 255, 255)
file.write_bytes(pack(">12H", 1, 20, 2, 0, 0, 51, 255, 2, 0, 0, 204, 255))
act(file)
check(p.render()[32, 48], (0.5, 0.1, 0.5, 0.8))
saved = [cm.snapshot(t, i) for i in range(5)]
for raw in (b"", pack(">HH", 4, 10), pack(">7H", 4, 1, 2, 0, 0, 9, 0), file.read_bytes()[:-1]):
    file.write_bytes(raw)
    try:
        cf.load(n, file, 0)
        raise AssertionError("accepted an invalid file")
    except ValueError:
        pass
    assert saved == [cm.snapshot(t, i) for i in range(5)]
act(file, True)
assert file.read_bytes()[:4] == pack(">HH", 4, 5)
ramp = bytes(range(256))
reverse = ramp[::-1]
alternating = bytes([0, 255] * 128)
data = alternating + ramp + reverse + ramp + bytes([196]) * 256
file2.write_bytes(data)
act(file2)
assert len(cm.snapshot(t, 0)) == 256
check(cm.response(t, 0), np.array(list(alternating)) / 255, 0.00025)
act(file2, True)
assert file2.read_bytes() == data
for raw, expected in (
    (reverse, (254, 254, 254, 1)),
    (ramp + reverse, (254, 1, 1, 1)),
    (ramp + reverse + ramp, (1, 254, 1, 1)),
    (reverse + reverse + ramp + ramp, (1, 254, 254, 1)),
    (data, (255, 0, 255, 196)),
):
    file2.write_bytes(raw)
    check(ct.read(file2, "AMP")[1][:, 1, 0] * 255, expected, 0.0002)

tonality.reset(t)
second = p.add("E06.24")
fx_mix.prepare(n)
n.inputs[fx_mix.AMOUNT].default_value = 50
tonality.set_points(t, 0, [(0, 0.4), (1, 0.9)])
tonality.set_points(t, 1, [(0, 0), (1, 0.6)])
check(p.render()[32, 48], (0.445, 0.575, 0.575, 1))
counts, label = tone_scope.samples(r, second)
assert label == "效果输入"
check(counts.argmax(axis=1) / 255, (0.445, 0.575, 0.575, 1))
m, c = tonality.curve(t, 0)
c.points[0].location.y = 0
m.update()
counts, label = tone_scope.samples(r, second)
check(counts.argmax(axis=1) / 255, (0.385, 0.475, 0.475, 1))
p.clear()
n = p.add("E06.18")
t = n.node_tree


def track(row, n):
    t = n.node_tree
    cm.keys(t, 0, 0)
    s.frame_set(30)
    j = cm.insert(t, 0, 0.5, 0.9, 30)
    ch = animation.resolve(row, cm.tag(n, 0, j))
    ch.set(1, 0.25 * 255)
    ch.insert(60)
    check(ch.times(), (0, 30, 60))
    assert not materials.edited(n)


def outputs(ratio=1):
    for tm, expected in ((0, 0.5), (15, 0.7), (30, 0.9), (60, 0.25), (0, 0.5)):
        actual = p.render(tm * ratio)[32, 48]
        print("CURVE", ratio, tm, actual, flush=True)
        check(actual, (expected, expected, expected, 1), 0.019)


track(r, n)
outputs()
s.frame_set(90)
cm.replace(t, 0, [(j / 255, 0.25 + 0.1 * j / 255) for j in range(256)], "VECTOR", 90)
check(p.render(90)[32, 48], (0.3, 0.3, 0.3, 1))
outputs()
assert len(list(cm.curves(t, 0))) == 256
tonality.reset(t)
track(r, n)
cm.remove(t, 0, 1)
assert {j for j, _ in cm.curves(t, 0)} == {0, 1}
check(p.render(30)[32, 48], (0.5, 0.5, 0.5, 1))

# Adjustment tree uses the same channels and local sampling.
p.clear()
s.frame_set(0)
adjust = engine.create(s, "ADJUST")
n = catalog.apply(s, adjust, "E06.18")
track(adjust, n)
outputs()
engine.delete(s, adjust)
s.frame_set(0)
r = p.row
n = p.add("E06.18")
t = n.node_tree
track(r, n)
uid = r.name
other = engine.duplicate(s, r)
copy = materials.effects(other.obj)[0].node_tree
assert copy != t
cm.remove(copy, 0, 1)
assert len(cm.snapshot(t, 0)) == 3
engine.delete(s, other)
r = p.row
model.select(s, r)
s.frame_set(0)
comp = compositions.nest(s, "曲线动画")
engine.change_span(s, comp, Span.read(comp).retime(200))
print("collapsed", comp.kind, flush=True)
outputs(2)
flat.toggle(s, comp)
print("external", comp.kind, comp.stage, flush=True)
outputs(2)
path = WORK / "curves.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(path))
bpy.ops.wm.open_mainfile(filepath=str(path))
p.scene = s = bpy.context.scene
outputs(2)
p.finish("curves")
