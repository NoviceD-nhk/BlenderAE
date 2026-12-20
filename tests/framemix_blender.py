# SPDX-License-Identifier: GPL-3.0-or-later
"""Frame blending belongs to footage and follows the active source occurrence."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from film_fixture import write_video
from frame_probe import WORK, FrameProbe

from blender_ae import (
    animation,
    compositions,
    engine,
    flat,
    frame_mix,
    materials,
    model,
    paintdata,
)
from blender_ae.timing import Span

w, h = 192, 112
p = FrameProbe("framemix", w, h, 3)
s = p.scene
rng = np.random.default_rng(489)
base = rng.integers(60, 240, (h // 4, w // 4, 3), np.uint8).repeat(4, axis=0).repeat(4, axis=1)


def pan(i):
    return np.roll(base, (4 * i, 12 * i), (0, 1))


clip = [pan(0), pan(2), pan(1)] + [np.full_like(base, c) for c in (32, 178, 251)]
p.row = engine.load(s, write_video(WORK / "speed.avi", clip, fps=30))


def inner(raw):
    return raw[10:-10, 25:-25, :3]


def test(t, want, label, tol=0.003):
    im = p.render(t)
    error = abs(inner(im) - inner(want)).mean()
    print("MIX", label, error, flush=True)
    assert error < tol and im[1:-1, 1:-1, 3].min() > 0.96


a, b, mid, d, e, f = [p.render(i) for i in range(6)]
uid = p.row.name
engine.change_span(s, p.row, Span.read(p.row).retime(200))
test(1, a, "default")
assert frame_mix.set_mode(s, uid) == "帧混合"
test(1, (a + b) * 0.5, "mix")
assert frame_mix.set_mode(s, uid) == "像素运动"
assert not materials.effects(p.row.obj)
test(1, mid, "pixel")
s.bae.frame_blending = False
test(1, a, "off")
s.bae.frame_blending = True
test(1, mid, "on")
p.add("E02.11", 模糊度=0)
test(1, mid, "filter")
p.clear()
p.add("E19.07")
fx = {ch.label: ch for _, ch in materials.fx_controls(p.fx)}
fx["方法"].set(0, 2)
fx["调整时间方式"].set(0, 2)
fx["源帧"].set(0, 0.5)
test(1, (a + b) * 0.5, "独立时间扭曲")
p.clear()
test(1, mid, "clear")


def bank(r):
    return paintdata.bank(materials.tree_for(r.obj).nodes["BA.FrameMix"].node_tree)


other = engine.duplicate(s, p.row)
assert other.frame_mix == 2 and bank(other) != bank(p.row)
oid = other.name
engine.change_span(s, other, Span.read(other).retime(100))


def compare_sides(t):
    left, right = s.bae.layers[uid], s.bae.layers[oid]
    for i, r in enumerate((left, right)):
        r.obj.scale[:2] = (0.5, 0.5)
        r.obj.location.x = s.bae.width * ((i * 2 - 1) * 0.25)
    image = p.render(t)
    print("SPLIT", image[h // 2, w // 4, :3], image[h // 2, 3 * w // 4, :3], flush=True)
    assert abs(image[h // 2, w // 4, 0] - (d[h // 2, w // 2, 0] + e[h // 2, w // 2, 0]) / 2) < 0.01
    assert abs(image[h // 2, 3 * w // 4, 0] - f[h // 2, w // 2, 0]) < 0.01
    for r in (left, right):
        r.obj.scale[:2] = (1, 1)
        r.obj.location.x = 0


def select_both():
    model.select(s, p.row)
    s.bae.layers[oid].selected = True


select_both()
assert frame_mix.set_mode(s, uid) == "关闭"
assert not s.bae.layers[oid].frame_mix
assert frame_mix.set_mode(s, uid) == "帧混合"
engine.change_span(s, s.bae.layers[oid], Span.read(s.bae.layers[oid]).retime(140))
compare_sides(7)
engine.delete(s, s.bae.layers[oid])
assert frame_mix.set_mode(s, uid) == "像素运动"
rev = Span.read(p.row).reverse()
engine.change_span(s, p.row, rev)
# The first displayed source frame is clamped to the final image.
test(0, f, "reverse")
engine.change_span(s, p.row, rev.reverse())
test(1, mid, "reverse twice")
s.frame_set(0)
model.select(s, p.row)
p.row = compositions.nest(s, "层时间")
uid = p.row.name
assert p.row.kind == "FLAT"
test(1, mid, "nest")
other = engine.duplicate(s, p.row)
oid = other.name
engine.change_span(s, other, Span.read(other).retime(70))
compare_sides(7)
engine.delete(s, s.bae.layers[oid])
flat.toggle(s, p.row)
test(1, mid, "collapse")
flat.toggle(s, p.row)
test(1, mid, "un")
engine.remap(s, p.row)
time = animation.channels(p.row)["M"]
time.set(0, 1 / 30)
time.insert(5)
compositions.retime(s, p.row)
test(5, mid, "remap")
path = str(WORK / "frame_mixing.blend")
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
s = p.scene = bpy.context.scene
test(5, mid, "reload")
p.finish("framemix")
