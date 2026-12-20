"""Measure in-between frames against exact source translations, in EEVEE."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from film_fixture import write_video
from frame_probe import WORK, FrameProbe

from blender_ae import engine, film, materials, paintdata, references, sampling

w, h = 256, 144
p = FrameProbe("optical", w, h, 2)
s = p.scene
rng = np.random.default_rng(93)
base = rng.integers(60, 240, (h // 4, w // 4, 3), np.uint8).repeat(4, axis=0).repeat(4, axis=1)


def pan(i):
    return np.roll(base, (4 * i, 12 * i), (0, 1))


def people(i):
    frame = base // 8
    x = 28 + 10 * i
    frame[8:64, x : x + 64] = base[8:64, :64]
    x = 146 - 8 * i
    frame[78:136, x : x + 72] = base[78:136, :72]
    return frame


def cube(i):
    frame = np.zeros_like(base)
    frame[28:104, 36 + 12 * i : 96 + 12 * i] = 240
    return frame


def tilted(i):
    y = np.arange(h)
    x = 94 + i * 12 + np.round((0.5 - (y + 0.5) / h) * 12).astype(int)
    frame = base // 10
    for k, start in enumerate(x):
        frame[k, start : start + 60] = base[k, :60]
    return frame


reel = sum(([fn(i) for i in (0, 2, 1, 4, 3)] for fn in (pan, people, cube)), [])
reel.extend([base, base[::-1], cube(0), cube(1), cube(2), tilted(-1), tilted(0), tilted(1)])
video = write_video(WORK / "optical.avi", reel, fps=s.render.fps)
p.row = engine.load(s, video)


def inner(raw):
    return raw[8:-8, 24:-24, :3]


targets = [inner(p.render(i)) for i in (2, 7, 12)]
base_frame = p.render(0)
before = p.render(15)
after = p.render(16)
center = p.render(18)
skew = p.render(21)
p.add("E19.07")


def set_controls(**params):
    items = {ch.label: ch for _, ch in materials.fx_controls(p.fx)}
    for label, value in params.items():
        items[label].set(0, value)


set_controls(调整时间方式=2)
for i, target in enumerate(targets):
    set_controls(源帧=5 * i + 0.5)
    vals = []
    for method in (2, 3):
        set_controls(方法=method)
        actual = inner(p.render(1))
        vals.append(float(np.abs(actual - target).mean()))
    assert vals[0] > 0.036 and vals[1] < 0.003, (i, vals)
    print("MOTION TEST", i, vals, flush=True)

set_controls(源帧=0.9, 方法=1)
assert abs(p.render(0) - base_frame).mean() < 0.002
set_controls(方法=3, 源帧=0.5)
img = p.render()
assert img[1:-1, 1:-1, 3].min() > 0.96
set_controls(过滤=2)
assert abs(inner(p.render()) - targets[0]).mean() < 0.07
assert any(
    tree.nodes.get("BA.Image") and tree.nodes["BA.Image"].interpolation == "Cubic"
    for tree in sampling.samplers(p.fx.node_tree)
)
set_controls(过滤=1, 源帧=15.25)
assert np.abs(p.render() - before).mean() < 0.002
set_controls(源帧=15.75)
assert np.abs(p.render() - after).mean() < 0.002
set_controls(源帧=0, 左侧=12, 底部=15)
cropped = p.render()
assert np.std(cropped[18:-2, :11], axis=1).mean() < 0.001
assert np.std(cropped[:13, 16:-2], axis=0).mean() < 0.001
assert abs(base_frame - cropped).mean() > 0.02
set_controls(源帧=18, 左侧=0, 底部=0, 启用运动模糊=1, 快门角度=360)
assert abs(p.render() - center).mean() > 0.005
set_controls(快门控制=2)
s.render.motion_blur_shutter = 0
assert abs(p.render() - center).mean() < 0.002
s.render.motion_blur_shutter = 1
assert abs(p.render() - center).mean() > 0.005
p.clear()
p.add("E19.03")
assert abs(p.render(18, 快门角度=360) - center).mean() > 0.005
assert abs(p.render(18, 快门角度=0) - center).mean() < 0.002
p.clear()
p.add("E07.28")


def skew_error(a):
    pos = (a[6:-6, :, 0] > 0.033).argmax(axis=1)
    return pos.std()


assert skew_error(skew) > 2.8
for mode in (1, 2):
    assert skew_error(p.render(21, 方法=mode, 扫描方向=1, 果冻效应率=100)) < 0.6
    assert skew_error(p.render(21, 方法=mode, 扫描方向=2, 果冻效应率=100)) > 5
p.clear()
p.add("E19.07")
set_controls(调整时间方式=2, 源帧=0.5)
s.frame_set(0)
data = np.zeros((h, w, 4), np.float32)
data[:, : w // 2, 0:3] = 1
data[:, :, 3] = 1
im = bpy.data.images.new("Mask", width=w, height=h, alpha=True, float_buffer=True)
im.pixels.foreach_set(data.ravel())
im.pack()
mask_row = engine.create(s, "IMAGE", "mask", image=im)
mask_id = mask_row.name
p.row.solo = True
engine.refresh(s)
references.choose(s, p.row.obj, p.fx, 0, mask_id)
p.fx = materials.effects(p.row.obj)[0]
set_controls(显示=2)
a = p.render()
assert a[32, 45, 0] > 0.98 and a[32, 156, 0] < 0.02
set_controls(显示=3)
a = p.render()
assert a[32, 45, 3] > 0.98 and a[32, 156, 3] < 0.02
set_controls(显示=4)
a = p.render()
assert a[32, 45, 3] < 0.02 and a[32, 156, 3] > 0.98
references.choose(s, p.row.obj, p.fx, 0, references.NONE)
set_controls(显示=1)
clone = engine.duplicate(s, p.row)
p.row.solo = True
clone.solo = False
engine.refresh(s)
p.fx = materials.effects(p.row.obj)[0]
assert paintdata.bank(p.fx.node_tree) != paintdata.bank(materials.effects(clone.obj)[0].node_tree)
other = engine.load(s, write_video(WORK / "static.avi", [base] * 23, fps=s.render.fps))
p.fx = materials.effects(p.row.obj)[0]
references.choose(s, p.row.obj, p.fx, 1, other.name)
set_controls(源帧=0.5)
assert abs(inner(p.render(1)) - targets[0]).mean() > 0.18
references.choose(s, p.row.obj, p.fx, 1, references.NONE)
source = next(ch for _, ch in materials.fx_controls(p.fx) if ch.label == "源帧")
for frame, index in ((1, 5.5), (3, 10.5), (5, 0.5)):
    source.set(0, index)
    source.insert(frame)
assert abs(inner(p.render(5)) - targets[0]).mean() < 0.002
assert abs(inner(p.render(3)) - targets[2]).mean() < 0.002
a = p.render(1)
assert abs(inner(a) - targets[1]).mean() < 0.003
assert sum(x.nbytes for x in film.RECENT.values()) <= film.LIMIT
name = str(WORK / "optical-reload.blend")
bpy.ops.wm.save_as_mainfile(filepath=name)
bpy.ops.wm.open_mainfile(filepath=name)
s = p.scene = bpy.context.scene
p.fx = materials.effects(p.row.obj)[0]
assert abs(p.render(1) - a).mean() < 0.001
p.finish("optical")
