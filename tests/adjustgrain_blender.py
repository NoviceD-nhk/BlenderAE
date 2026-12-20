# SPDX-License-Identifier: GPL-3.0-or-later
"""Noise estimation, channel fidelity, preview, blending masks and source clocks."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import catalog, engine, materials, paths, references

p = FrameProbe("adjustgrain", 240, 120, 2)
s = p.scene
target = np.where(p.x < 0.5, 0.23, 0.72)
rng = np.random.default_rng(423)
noise = (0.025, 0.06, 0.048)
data = [target + rng.normal(0, sd, target.shape) for sd in noise]
p.image(*data)
src = p.render()
r = engine.create(s, "ADJUST")
n = p.fx = catalog.apply(s, r, "E13.10")
engine.refresh(s)
assert len(list(materials.controls(r.obj))) == 44
assert all(l.is_valid for l in n.node_tree.links)
assert not materials.edited(n)


def visible():
    return {ch.label for _, ch in materials.fx_controls(n, shown=True)}


assert "样本 1" not in visible() and "色度抑制" in visible() and "运动敏感度" not in visible()


def close(a, b, tol=0.009):
    assert np.allclose(a, b, atol=tol), np.max(abs(a - b))


def read(**params):
    return p.render(**params)


left = np.s_[24:104, 38:94, :3]
right = np.s_[24:104, 158:204, :3]

out = read(查看模式=4)
print("filtered", src[left].std((0, 1)), out[left].std((0, 1)), flush=True)
assert (out[left].std((0, 1)) < 0.65 * src[left].std((0, 1))).all()
close(out[left].mean((0, 1)), 0.23, 0.006)
close(out[right].mean((0, 1)), 0.72, 0.006)
assert out[20:90, 120, 1].mean() - out[20:90, 119, 1].mean() > 0.34
close(read(纹理=1), src)
mono = read(纹理=0.1, 模式=2, 绿色杂色深度减低=0)
close(mono[..., 1], src[..., 1])
assert "色度抑制" not in visible()
read(模式=1, 绿色杂色深度减低=1, 匹配颜色=(0.23, 0.23, 0.23, 1), 匹配容差=0.16, 匹配柔和度=0.02)
extent = tuple(r.obj.get("bae_size"))
sample = read(
    查看模式=2,
    样本选择=2,
    样本数量=1,
    样本大小=20,
    采样框颜色=(0, 1, 0, 1),
    **{"样本 1": (-extent[0] * 0.25, 0, 0)},
)
assert "样本 1" in visible() and "样本 2" not in visible()
print("sample", sample[58:62, 68:73, 1].max(), flush=True)
assert sample[58:62, 68:73, 1].max() > 0.5
close(sample[right], src[right])
read(样本选择=1, 样本数量=8, 样本大小=24)
assert abs(n.inputs["样本 1"].default_value[0] + extent[0] * 0.25) < 0.00001


aid = r.name
original = p.uid
p.row = None
a = p.image(0.0, 0.0, 0.0, 0.25)
a.enabled = False
other = a.name
p.fx = n
r = s.bae.layers[aid]
engine.refresh(s)
references.choose(s, r.obj, n, 0, other)
assert not materials.edited(n)
test = read(查看模式=3, 反转匹配=False, 蒙版模式=2)
print("REF", test[left].mean(), test[right].mean(), flush=True)
close(test[left].mean(), 0.25, 0.02)
close(test[right].mean(), 0)
union = read(结合匹配和蒙版使用=2)
close(union[left].mean(), 1, 0.02)
close(union[right].mean(), 0.25, 0.02)
close(read(匹配颜色使用=1, 蒙版模式=4)[left].mean(), 0.75, 0.02)
mask = paths.append(a, [(-4.5, -2), (-0.01, -2), (-0.01, 2), (-4.5, 2)])
references.choose(s, r.obj, n, 0, other, 2)
masked = read(蒙版模式=2)
print("MASK", masked[60, [60, 180], 0], flush=True)
close(masked[60, [60, 180], 0], [0.25, 0], 0.02)
fx = materials.add(a.obj, "INVERT")
references.choose(s, r.obj, n, 0, other, 3)
inv = read(蒙版模式=1)
print("FX", inv[60, [60, 180], 0], flush=True)
close(inv[60, [60, 180], 0], [0.25, 0], 0.02)
references.choose(s, r.obj, n, 0, references.LOCAL)
close(read(蒙版模式=2)[left].mean(), 1, 0.02)
references.choose(s, r.obj, n, 0, other, 1)
engine.delete(s, a)
assert references.uid(n, 0) == references.NONE
close(read(匹配颜色使用=3)[right].mean(), 0)

engine.delete(s, s.bae.layers[aid])
p.uid = original
data = [target + rng.normal(0, np.where(p.x < 0.5, sd * 0.1, sd * 1.6), target.shape) for sd in noise]
p.image(*data)
src = p.render()
r = engine.create(s, "ADJUST")
n = p.fx = catalog.apply(s, r, "E13.10")
p.params(查看模式=4, 样本选择=2, 样本数量=1, 样本大小=38)
engine.refresh(s)
location = next(ch for _, ch in materials.fx_controls(n) if ch.label == "样本 1")
for frame, val in [(0, -0.25), (10, 0.25)]:
    location.set(0, extent[0] * val)
    location.set(1, 0.0)
    location.insert(frame)
raw = src[right].std((0, 1))
for frame in (10, 0, 10):
    processed = p.render(frame)[right].std((0, 1))
    print("KEY", frame, raw, processed, flush=True)
    assert ((processed < raw * 0.65) if frame else (processed > raw * 0.9)).all()
engine.delete(s, r)
import bpy

assert not [g for g in bpy.data.node_groups if g.get("bae_sampler") or g.get("bae_iteration")]
p.finish("adjustgrain")
