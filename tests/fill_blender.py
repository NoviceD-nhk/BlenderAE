"""Disconnected islands, tolerance, alpha, keyframes and threshold diagnostics."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe

from blender_ae import fill, paintdata

p = FrameProbe("fill", 144, 96, 3)
s = p.scene


def check():
    rng = np.random.default_rng(3)
    for density in (0.1, 0.4, 0.62, 0.85):
        buf = rng.random((150, 180)) < density
        buf[50, 20] = True
        expected = np.zeros_like(buf)
        stack = [(50, 20)]
        while stack:
            y, x = stack.pop()
            if 0 <= y < 150 and 0 <= x < 180 and buf[y, x] and not expected[y, x]:
                expected[y, x] = True
                stack.extend(((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)))
        assert np.array_equal(fill.flood(buf, 20, 50), expected)


check()
red = np.where((p.x > 0.4) & (p.x < 0.6), 0.4, 0.0)
p.image(red, 0, 0)
w, h = p.row.obj["bae_size"]
n = p.add("E09.20", 填充点=(-0.25 * w, 0, 0), 描边=1, 填充颜色=(0, 1, 0, 1))
a = p.render()
assert a[50, 30, 1] > 0.99 and a[50, 98, 1] < 0.01
d = p.render(查看阈值=True)
assert d[50, 30, 0] > 0.99 and d[50, 98, 0] > 0.99 and d[50, 72, 0] < 0.01
b = p.render(查看阈值=False, 容差=150)
assert b[..., 1].mean() > 0.97
e = p.render(容差=5, 描边=6, 描边宽度=8)
assert e[50, 55, 1] > 0.85 and e[50, 30, 1] < 0.01
p.params(描边=1)
ch = paintdata.channels(n)["填充点"]
for t, x in [(0, -0.25), (10, 0.25)]:
    ch.set(0, x * w)
    ch.insert(t)
assert p.render(10)[50, 98, 1] > 0.99 and p.render(0)[50, 98, 1] < 0.01
bpy.ops.wm.save_as_mainfile(filepath=str(WORK / "fill.blend"))
bpy.ops.wm.open_mainfile(filepath=str(WORK / "fill.blend"))
p.scene = bpy.context.scene
p.fx = None
assert p.render(10)[50, 98, 1] > 0.99
p.clear()
p.image(0, 0, 0, 1 - p.disc)
p.add("E09.20", 填充选择器=3)
assert p.render()[48, 72, 0] > 0.99
assert p.render(填充选择器=2)[48, 72, 3] < 0.01
p.clear()
p.finish("fill")
