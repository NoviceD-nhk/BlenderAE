# SPDX-License-Identifier: GPL-3.0-or-later
"""Track mattes are isolated layer renders, including text, motion and the final effect chain."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from film_fixture import write_video
from frame_probe import WORK, FrameProbe

from blender_ae import (
    blending,
    compositions,
    deform,
    engine,
    flat,
    layer_stack,
    materials,
)
from blender_ae.timing import Span

p = FrameProbe("matte", 144, 96, 5)
s = p.scene
rows = s.bae.layers
a = np.array([0.24, 0.71, 0.43])
fill = engine.create(s, "SOLID", "被遮罩的图层", size=(14, 10), color=(*a, 1.0))
uid = fill.name
source = engine.create(s, "CUBE", "立方体遮罩")
source.obj.rotation_euler = (0.23, 0.08, -0.42)


def bind(target, src, mode):
    blending.set_matte(s, rows[target], rows[src], mode)


def near(v, x, tol=0.02):
    assert np.allclose(v, x, atol=tol), (v, x)


def delete(r):
    engine.delete(s, r)


def channel(frame=0):
    result = p.render(frame)
    print("alpha", frame, np.round(result[48, [30, 72, 114], 3], 3), flush=True)
    return result[:, :, 3]


raw = source.name
rows[uid].enabled = False
engine.refresh(s)
actual = channel()
assert actual.mean() > 0.01
rows[uid].enabled = True
bind(uid, raw, "ALPHA")
assert not source.enabled
v = channel()
assert np.mean(abs(v - actual)) < 0.006
bind(uid, raw, "ALPHA_INV")
near(channel(), 1 - actual, 0.033)
assert len(source.obj.data.vertices) == 8
source.obj.location.x = 2
changed = channel()
assert np.abs(v + changed - 1).mean() > 0.03
delete(source)
assert not rows[uid].matte_id and not layer_stack.current(s)
near(channel()[48, 72], 1)
# Full rasterized text as a travelling, shareable source.
src = engine.create(s, "TEXT", text="Ae 3D", color=(1, 1, 1, 1))
raw = src.name
src.obj.scale[:] = (1.35, 1.35, 1.35)
bind(uid, raw, "ALPHA")
v = channel()
assert 0.002 < v.mean() < 0.24
assert np.count_nonzero((v > 0.01) & (v < 0.99)) > 20
rows[raw].enabled = True
engine.refresh(s)
bind(uid, raw, "LUMA")
assert rows[raw].enabled
rows[raw].enabled = False
engine.refresh(s)
v1 = channel()
assert np.mean(abs(v1 - v)) < 0.014
rows[raw].obj.location.x = 1.4
assert abs(channel() - v).mean() > 0.01
delete(rows[raw])
# The luma is measured after opacity and masks. A white source can be
# inverted with an ordinary material effect and then reused by both fills.
src = engine.create(s, "SOLID", color=(0.9, 0.3, 0.8, 0.55))
raw = src.name
deform.mask(src, [(-5, -3), (0.9, -3), (0.9, 3), (-5, 3)])
bind(uid, raw, "LUMA")
lum = (0.9 * 0.2126 + 0.3 * 0.7152 + 0.8 * 0.0722) * 0.55
near(channel()[48, [30, 72, 114]], [lum, lum, 0])
fx = materials.add(src.obj, "INVERT")
fx.inputs["强度"].default_value = 1
near(channel()[48, [30, 72, 114]], [0.55 - lum, 0.55 - lum, 0])
bind(uid, raw, "LUMA_INV")
near(channel()[48, [30, 72, 114]], [0.45 + lum, 0.45 + lum, 1])
bind(uid, raw, "ALPHA")
rows[uid].obj.scale.x = 0.32
rows[uid].obj.location.x = -2.4
second = engine.create(s, "SOLID", "另一图层", size=(3, 7), color=(0.79, 0.1, 0.3, 1.0)).name
rows[second].obj.location.x = 0.7
bind(second, raw, "ALPHA")
assert len(layer_stack.layers(s)) == 3
near(channel()[48, [30, 72, 114]], [0.55, 0.55, 0])
try:
    bind(raw, uid, "ALPHA")
except ValueError:
    pass
else:
    raise AssertionError("Circular matte")
assert not rows[raw].matte_id
delete(rows[second])
rows[uid].obj.scale.x = 1
rows[uid].obj.location.x = 0
for r in rows:
    r.selected = r.kind == "SOLID"
v = channel()
nested = compositions.nest(s, "蒙版和图层")
assert nested.kind == "FLAT", nested.kind
assert np.mean(abs(channel() - v)) < 0.024
flat.toggle(s, nested)
assert np.mean(abs(channel() - v)) < 0.024
delete(nested)
# A real video source has different brightness on different frames.
uid = engine.create(s, "SOLID", size=(10, 9), color=(*a, 1)).name
pixels = np.full((96, 144, 3), 255, dtype=np.uint8)
pixels[:, :72] = 0
path = write_video(WORK / "travel.avi", [pixels] * 4 + [255 - pixels] * 4, fps=s.render.fps)
src = engine.load(s, path, 0)
bind(uid, src.name, "LUMA")
near(channel(1)[48, [30, 114]], [0, 1])
near(channel(6)[48, [30, 114]], [1, 0])
engine.change_span(s, src, Span.read(src).retime(200))
near(channel(6)[48, [30, 114]], [0, 1])
near(channel(11)[48, [30, 114]], [1, 0])
near(channel(24)[48, [30, 114]], [0, 0])
bind(uid, src.name, "LUMA_INV")
near(channel(24)[48, [30, 114]], [1, 1])
s.render.film_transparent = False
engine.refresh(s)
assert channel(1)[48, 114] > 0.98
blending.remove_matte(rows[uid])
assert not layer_stack.current(s) and len(s.view_layers) == 1
p.finish("matte")
