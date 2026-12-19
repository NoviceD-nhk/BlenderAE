"""Test the resampling footprint, channel choices, fit shortcuts and grain matching."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import engine, enhance

p = FrameProbe("enhance", 160, 96, 6)
s = p.scene
y, x = np.mgrid[:32, :40]
a = np.ones((32, 40, 4), np.float32)
a[..., 0] = x // 3 % 2
a[..., 1] = 0.5
a[..., 2] = x % 2
a[..., 3] = (x - 19.5) ** 2 + (y - 15.5) ** 2 < 14**2
pic = bpy.data.images.new("圆形", width=40, height=32, alpha=True, float_buffer=True)
pic.colorspace_settings.name = "Non-Color"
pic.pixels.foreach_set(a.ravel())
pic.update()
pic.pack()
pixel = s.bae.width / 160
p.row = engine.create(s, "IMAGE", "小图", image=pic, size=(pixel * 40, pixel * 32), color=(1, 1, 1, 1))
base = p.render()
n = p.add("E07.17")
b = p.render()
print("diff", np.abs(b - base).mean(), flush=True)
assert np.abs(b - base).mean() < 0.005
o = p.row.obj
enhance.fit(s, p.row, n["bae_fx"], 1)
assert abs(n.inputs["缩放"].default_value - 300) < 1.0e-3
big = p.render()
print("area", base[..., 3].sum(), big[..., 3].sum(), flush=True)
assert 8.65 < big[..., 3].sum() / base[..., 3].sum() < 9.35
assert big[45, 40, 3] > 0.65 and big[45, 31, 3] < 0.03
lin = p.render(**{"Alpha 通道": 1})
assert np.abs(lin[..., 3] - big[..., 3]).mean() > 0.0002
hard = p.render(细节=95)
soft = p.render(减少杂色=100)
print("detail", hard[30:66, 60:100, 2].std(), soft[30:66, 60:100, 2].std(), flush=True)
assert hard[30:66, 60:100, 2].std() > soft[30:66, 60:100, 2].std() * 1.5
enhance.fit(s, p.row, n["bae_fx"], 0)
assert abs(n.inputs["缩放"].default_value - 400) < 1.0e-3
p.clear()
assert not any(getattr(m, "node_group", None) and m.node_group.get("bae_padding") for m in o.modifiers)
p.finish("enhance")
