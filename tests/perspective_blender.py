"""Validate bevel boundaries, projection axes, stereo eyes and bump shading."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import engine, references

p = FrameProbe("perspective")
s = p.scene
p.image(0.3, 0.32, 0.38, p.disc)
base = p.render()
p.add("E15.02", 边缘厚度=6)
soft = p.render()
print(
    "ALPHA",
    np.abs(soft[..., 3] - base[..., 3]).mean(),
    np.max(abs(soft[..., 3] - base[..., 3])),
    flush=True,
)
ring = ((p.x - 0.5) * p.w) ** 2 + ((p.y - 0.5) * p.h) ** 2
inside, outside = ring < 28**2, ring > 36**2
assert soft[inside, 3].min() > 0.99 and soft[outside, 3].max() < 0.01
assert abs(soft[..., 3].sum() - base[..., 3].sum()) < 65
assert np.max(abs(soft - base)) > 0.25
assert np.allclose(soft[40, 64], base[40, 64], atol=0.01)
assert np.max(abs(soft - p.render(灯光角度=135))) > 0.4
p.clear()
p.add("E15.03", 边缘厚度=6)
assert abs(p.render()[inside] - base[inside]).mean() < 0.003
r = p.image()
p.add("E15.03", 边缘厚度=6)
edge = p.render()
assert edge[40, 2, 0] > 0.18 and edge[40, 125, 0] < 0.85
p.clear()
base = p.render()
p.add("E14.00")
assert abs(p.render() - base).mean() < 0.01
tilt = p.render(倾斜=56)
assert 0.35 < tilt[..., 3].mean() < 0.75
wire = p.render(绘制预览线框=True)
assert 0.004 < wire[..., 3].mean() < 0.16
p.clear()
p.add("E15.06", 半径=28)
ball = p.render()
assert abs(ball[..., 3].sum() - np.pi * 28**2) < 60
assert ball[40, 64, 3] > 0.98
assert abs(p.render(**{"旋转 Y": 90}) - ball).mean() > 0.018
p.clear()
p.add("E15.04")
can = p.render()
assert 0.28 < can[..., 3].mean() < 0.35
assert np.abs(p.render(**{"旋转 X": 45}) - can).mean() > 0.05
p.clear()
p.add("E15.05")
a = p.render()
assert abs(a - p.render(水平平移=35)).mean() > 0.02
assert abs(a - p.render(映射=3, 水平平移=0)).mean() > 0.03
p.clear()
src = engine.create(s, "SOLID", "右眼", color=(0.83, 0.21, 0.13, 1))
src.obj.location = (20, 20, 0)
r = p.row
fx = p.add("E15.01")
references.choose(s, r.obj, fx, 1, src.name)
stereo = p.render()
other = p.render(左右互换=True)
assert np.allclose(stereo[40, 90, :3], [0.83, 0.21, 0.13], atol=0.02)
assert np.allclose(other[40, 26], stereo[40, 90], atol=0.02)
assert abs(stereo[40, 32, 0] - 0.5) < 0.04
p.clear()
for code in ("E17.04", "E17.08"):
    fx = p.add(code)
    a = p.render()
    assert abs(a - p.render(高度=0)).mean() > 0.04
    p.params(高度=36)
    references.choose(s, r.obj, fx, 0, src.name)
    b = p.render()
    assert np.abs(a - b).mean() > 0.03
    p.clear()
p.finish("perspective")
