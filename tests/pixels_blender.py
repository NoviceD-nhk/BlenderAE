# SPDX-License-Identifier: GPL-3.0-or-later
"""Fractional boxes, local effect masks, upstream colour and retimed sources."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from film_fixture import write_video
from frame_probe import WORK, FrameProbe

from blender_ae import (
    animation,
    catalog,
    compositions,
    engine,
    expressions,
    fx_mix,
    materials,
    paths,
)
from blender_ae.timing import Span

p = FrameProbe("pixels", 160, 100, 3)
s = p.scene


def sample():
    entry = catalog.apply(s, p.row, "P07.13")
    return [ch for _, ch in expressions.controls(p.row.obj, entry)]


def check(t, rgba, tol=0.004):
    s.frame_set(t)
    actual = controller.values()
    assert not p.row.obj.get("bae_sample_error")
    print(t, "RGBA", np.round(actual, 4), flush=True)
    assert np.allclose(actual, rgba, atol=tol), (t, actual, rgba)


p.image(np.where(p.x < 0.5, 0.25, 0), 0, np.where(p.x > 0.5, 0.75, 0), np.where(p.x < 0.5, 0.25, 0.75))
point, radius, controller = sample()
check(0, (0.25, 0, 0.75, 0.5))
point.set(0, -0.25 / 16)
check(0, (0.5, 0, 0.5, 0.375))
point.set(0, 0)
mask = paths.append(p.row, [(-4, -2), (0, -2), (0, 2), (-4, 2)])
mask.inputs["羽化"].default_value = 0
check(0, (1, 0, 0, 0.125))
inv = p.add("E04.06")
check(0, (0, 1, 1, 0.125))
fx_mix.set_masks(p.row.obj, inv, [0])
check(0, (0, 0.25, 1, 0.5))
inv.inputs["效果不透明度"].default_value = 50
check(0, (0.125, 0.125, 0.875, 0.5))
point.set(0, 4.8)
radius.set(0, 16)
check(0, (0, 0, 1, 0.45), 0.01)
p.clear()
engine.delete(s, p.row)
r = engine.create(s, "SOLID", "封面", size=(1.8, 1.8), color=(0.2, 0.5, 0.7, 1), duration=10)
ch = animation.channels(r)["P"]
for t, x in ((0, 0), (4, 2)):
    ch.set(0, x)
    ch.insert(t)
n = materials.add(r.obj, "INVERT")
n.inputs["强度"].default_value = 1
s.frame_set(0)
p.row = compositions.nest(s, "手部")
point, radius, controller = sample()
check(0, (0.8, 0.5, 0.3, 1))
check(4, (0, 0, 0, 0))
engine.change_span(s, p.row, Span.read(p.row).retime(200))
point.set(0, 2)
check(8, (0.8, 0.5, 0.3, 1))
check(0, (0, 0, 0, 0))
engine.delete(s, p.row)
s.frame_set(0)
white = np.ones((p.h, p.w, 3), np.uint8)
path = write_video(
    WORK / "取色素材.avi",
    [white * np.array(rgb, np.uint8) for rgb in ((255, 0, 0), (0, 255, 0), (0, 0, 255), (160, 128, 90))],
    fps=s.render.fps,
)
p.row = engine.load(s, path, 0)
point, radius, controller = sample()
for i in (0, 2, 1, 0, 2):
    check(i, (*np.eye(3)[i], 1))
engine.change_span(s, p.row, Span.read(p.row).retime(200))
check(2, (0, 1, 0, 1))
check(4, (0, 0, 1, 1))
s.frame_set(6)
mean = p.render(6)[30:70, 50:110].mean(axis=(0, 1))
check(6, mean, 0.01)
p.finish("pixels")
