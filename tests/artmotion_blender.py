# SPDX-License-Identifier: GPL-3.0-or-later
"""Velocity, retiming and masks of independent moving artwork and video."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import bpy
import numpy as np
from film_fixture import write_video
from frame_probe import WORK, FrameProbe

from blender_ae import (
    animation,
    blending,
    catalog,
    compositions,
    engine,
    flat_pixels,
    materials,
    model,
    paths,
)
from blender_ae.dialogs import finish
from blender_ae.timing import Span

p = FrameProbe("artmotion", 160, 100, 3)
s = p.scene


def card(name, direction):
    r = engine.create(
        s,
        "SOLID",
        name,
        size=(1, 1),
        color=(1, 0.06, 0.12, 1) if direction == 1 else (0.12, 0.9, 0.34, 1),
        duration=24,
    )
    ch = animation.channels(r)["P"]
    for f, x in [(0, -2.5), (10, 2.5)]:
        ch.set(0, direction * x)
        ch.set(1, direction * 1)
        ch.insert(f)
    for fc in ch.fcurves():
        for k in fc.keyframe_points:
            k.interpolation = "LINEAR"
    return r.name


ids = [card("上", 1), card("下", -1)]
model.select_ids(s, ids)
s.frame_set(0)
p.row = compositions.nest(s, "两只手")
assert p.row.kind == "FLAT"


def check(t, x0, x1, span):
    rendered = p.render(t)
    for y, center in ((66, x0), (34, x1)):
        alpha = rendered[y, :, 3]
        width = np.count_nonzero(alpha > 0.1)
        x = np.sum((np.arange(160) + 0.5) * alpha) / np.sum(alpha)
        print("frame", t, y, x.round(3), width, flush=True)
        assert abs(x - center) < 0.05 and width == span, (x, width, center, span)
        assert abs(np.sum(alpha) - 16) < 0.09
    return rendered


t0 = check(2, 56, 104, 16)
check(3, 64, 96, 16)


def set_controls(**params):
    f = {c.label: c for _, c in materials.controls(p.row.obj)}
    for key, value in params.items():
        f[key].set(0, value)
    finish(bpy.context)


p.add("E19.07")
set_controls(调整时间方式=2, 源帧=2.5, 方法=1)
check(8, 56, 104, 16)
set_controls(方法=2)
check(8, 60, 100, 24)
set_controls(方法=3)
check(8, 60, 100, 16)
set_controls(启用运动模糊=True, 快门角度=360)
blur = p.render(8)
print("SHUTTER", np.count_nonzero(blur[66, :, 3] > 0.1), flush=True)
assert np.count_nonzero(blur[66, :, 3] > 0.1) > 19
set_controls(启用运动模糊=False, 调整时间方式=1, 速度=50)
check(5, 58, 102, 16)
engine.change_span(s, p.row, Span.read(p.row).retime(200))
check(10, 58, 102, 16)
engine.change_span(s, p.row, Span.read(p.row).retime(100))
p.clear()
p.add("E19.03", 快门角度=360)
assert np.count_nonzero(p.render(2)[66, :, 3] > 0.1) > 19
assert np.mean(abs(p.render(2, 快门角度=0) - t0)) < 0.002
p.clear()
p.add("E07.28", 果冻效应率=0)
assert np.mean(abs(p.render(2) - t0)) < 0.002
assert abs(p.render(2, 果冻效应率=100) - t0).sum() > 100
p.clear()
engine.delete(s, p.row)

s.frame_set(0)
rng = np.random.default_rng(93)
base = rng.integers(50, 240, (25, 40, 3), np.uint8).repeat(4, axis=0).repeat(4, axis=1)


def pan(i):
    return np.roll(base, (4 * i, 8 * i), (0, 1))


def two(i):
    data = base // 8
    for y, x in ((5, 20 + 6 * i), (54, 90 - 6 * i)):
        data[y : y + 40, x : x + 48] = base[y : y + 40, 0:48]
    return data


reel = [fn(i) for fn in (pan, two) for i in (0, 2, 1, 4, 3)]
path = write_video(WORK / "artmotion.avi", reel, fps=s.render.fps)
p.row = engine.load(s, path, 0)
s.frame_set(0)
p.row = compositions.nest(s, "视频预合成")
assert flat_pixels.identity(p.row)
zone = np.s_[7:-7, 12:-12, :3]
targets = [p.render(i)[zone] for i in (2, 7)]
p.add("E19.07")
for i, target in enumerate(targets):
    errors = []
    for method in (2, 3):
        set_controls(调整时间方式=2, 源帧=5 * i + 0.5, 方法=method)
        errors.append(float(abs(p.render(1)[zone] - target).mean()))
    print("movie", i, errors, flush=True)
    assert errors[0] > 0.03 and errors[1] < 0.006
p.clear()
engine.delete(s, p.row)
p.row = None
s.frame_set(0)
base = p.image(p.x * 0.5, p.y * 0.5, p.x * 0.4 + 0.2).name
hand = engine.create(s, "SOLID", "手", size=(4, 3), color=(0.76, 0.2, 0.46, 0.93))
hid = hand.name
hand.obj.location[:] = (0.5, 0, 0)
hand.obj.rotation_euler.z = 0.18
hand.blend = "SCREEN"
ch = animation.channels(hand)["A"]
ch.set(0, 0.24)
ch.insert(0)
ch.set(0, 1.31)
ch.insert(9)
f = catalog.apply(s, hand, "E04.06")
mask = engine.create(s, "SOLID", "暗部", size=(5, 2.5), color=(1, 1, 1, 0.66))
mid = mask.name
m = paths.append(mask, [(-2, -1), (2, -1), (2, 1), (-1, 1)])
m.inputs["羽化"].default_value = 0.08
blending.set_matte(s, s.bae.layers[hid], mask, "ALPHA")
model.select_ids(s, [base, hid, mid])
s.frame_set(0)
p.row = compositions.nest(s, "手臂测试")
print(p.row.kind, p.row.stage, flush=True)
for i in (0, 4, 9):
    frame = flat_pixels.Frame(p.row.source, i, (p.w, p.h)).render()
    actual = p.render(i)
    diff = abs(frame - actual)
    assert diff.mean() < 0.006 and np.mean(diff > 0.03) < 0.03
    print(
        "DIFF", i, diff.mean(), diff.max(), (diff > 0.03).sum(), frame[60, 78], actual[60, 78], flush=True
    )
for mode, _ in sum(flat_pixels.mixmath.GROUPS, ()):
    r = p.row.source.bae.layers[hid]
    r.blend = mode
    frame = flat_pixels.Frame(p.row.source, 3, (100, 60)).render()
    assert np.isfinite(frame).all(), mode

p.finish("artmotion")
