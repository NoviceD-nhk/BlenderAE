# SPDX-License-Identifier: GPL-3.0-or-later
"""Selective grading on a textured layer with animated control points."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import FrameProbe

from blender_ae import fx_clip

p = FrameProbe("secondary", 120, 68, 3)
s = p.scene
data = np.array([[0.78, 0.08, 0.12], [0.78, 0.12, 0.08], [0.12, 0.78, 0.16], [0.4, 0.4, 0.4]], np.float32)
tints = data[(p.x * 4).astype(int)]
alpha = np.where(p.y < 0.3, 0.54, 1.0)
row = p.image(*(tints * alpha[:, :, None]).transpose(2, 0, 1), alpha=alpha)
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

from blender_ae import grade_hsl as hsl


def select(mode, j):
    hsl.pick(n, mode, data[j], 0)
    print("ranges", [hsl.values(n, i) for i in range(3)], flush=True)


def sample(wanted, **opts):
    a = p.render(**opts)
    print("KEY", a[32, 15::30, 0].round(3), flush=True)
    assert np.max(abs(a[:, :, 3] - base[:, :, 3])) < 0.01
    assert np.allclose(a[32, 15::30, 0], wanted, atol=0.03)


select("set", 0)
sample([1, 1, 0, 0], 显示选区=True, 选区视图=3)
sample([0, 0, 1, 1], 反转选区=True)
p.params(反转选区=False)
select("plus", 2)
sample([1, 1, 1, 0])
select("minus", 2)
sample([1, 1, 0, 0])
select("set", 3)
sample([0, 0, 0, 1])
hsl.reset(n, 0)
sample([0, 0, 1, 0])
sample([0, 0, 0.12, 0], 选区视图=2)
sample([0.18, 0.18, 0.12, 0.18], 选区视图=1)
corrected = p.render(显示选区=False, 辅助饱和度=0)
show(corrected, "desaturate")
assert np.ptp(corrected[32, 75, :3]) < 0.02
assert np.max(abs(corrected[32, 15] - base[32, 15])) < 0.02
mid = p.render(辅助中间调亮度=60)
assert mid[32, 75, 0] > corrected[32, 75, 0] + 0.22
three = p.render(校正色轮=2)
assert three[32, 75, 0] < mid[32, 75, 0] - 0.05
key = p.render(显示选区=True, 选区视图=3)
blur = p.render(选区模糊=4)
print("blur", abs(blur - key).mean(), flush=True)
assert abs(blur - key).mean() > 0.005
fx_clip.reset(n, row.obj)
assert abs(neutral - p.render()).mean() < 0.005
print("HSL PASS", flush=True)
from blender_ae import grade_widgets

p.image(0.43, 0.39, 0.36)
n = p.add("E06.26")
grade_widgets.white_balance(n, p.render()[32, 44], 0)
fixed = p.render()[32, 44, :3]
print("neutralized", fixed, flush=True)
assert np.ptp(fixed) < 0.009
p.finish("SECONDARY")
