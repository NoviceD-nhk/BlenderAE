"""Check propagation, a reflecting wall, layer time and Snell's law with real frames."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import engine, materials, paintdata, references
from blender_ae.timing import Span

p = FrameProbe("water", 288, 144, 5)
s = p.scene
wall = (abs(p.x - 0.5) < 0.025).astype(float)
floor = p.image(wall, wall, wall)
terrain = floor.name
wall_ref = p.render()
floor.obj.location.x = 40
p.row = engine.create(s, "SOLID")
surface = p.row.name
fx = p.add("E16.17", **{"位置 1": (-1.5, 0, 0), "波速": 28, "阻尼": 3, "网格分辨率": 160, "频率 1": 2.75})
assert references.slots(fx) == ["地面图层"]
still = p.render(0)
assert abs(still[4:-4, 4:-4, 0] - 0.5).max() < 0.003
a = p.render(39)
assert a[10:-10, 170:188, 0].std() > 0.015
references.choose(s, p.row.obj, fx, 0, terrain)
b = p.render(39)
print("energy", a[10:-10, 164:188, 0].std(), b[10:-10, 164:188, 0].std(), flush=True)
assert b[10:-10, 164:188, 0].std() < 0.003
assert b[10:-10, 100:130, 0].std() > 0.04
assert abs(b[:, 94:130, 0] - a[:, 94:130, 0]).mean() > 0.01
assert b[:, 142:146, 3].mean() < 0.03
c = p.render(39, 视图=2)
assert (c[..., 1] - c[..., 0]).max() > 0.25
d = p.render(39, 视图=1)
assert abs(b - d).mean() < 0.001

# Rewinding through checkpoints and changing layer stretch preserve local time.
p.render(77)
assert abs(p.render(39) - b).mean() < 0.001
assert abs(p.render(9, 预卷时间=1.0) - b).mean() < 0.001
p.params(预卷时间=0)
before = Span.read(p.row)
engine.change_span(s, p.row, before.retime(200))
assert abs(p.render(78) - b).mean() < 0.001
engine.change_span(s, p.row, before)
second = p.render(39, **{"类型 2": 3, "位置 2": (1.0, 0.0, 0.0), "角度 2": 22})
assert second[10:-10, 164:188, 0].std() > 0.025
assert abs(p.render(39, **{"相位 2": 180}) - second).mean() > 0.01
ctrl = paintdata.channels(fx)["位置 1"]
ctrl.set(0, -1.0)
ctrl.insert(10, 0)
ctrl.set(0, -3.5)
ctrl.insert(40, 0)
keyed = p.render(50)
assert abs(keyed - second).mean() > 0.01
p.render(4)
p.render(32)
assert abs(keyed - p.render(50)).mean() < 0.001
bank = paintdata.bank(fx.node_tree)
clone = engine.duplicate(s, p.row)
copied = materials.effects(clone.obj)[0]
assert paintdata.bank(copied.node_tree) != bank
engine.delete(s, clone)

# Feed the simulated layer's effects, including animated positions, into water.
p.row.obj.location.x = -50
p.row = None
p.image(0.12 + p.x * 0.31, 0.38 + 0.22 * p.y, 0.59 + 0.13 * p.checks)
base = p.render(0)
water = p.add("E16.01", 水面不透明度=0)
assert references.slots(water) == ["水面", "底部", "天空"]
references.choose(s, p.row.obj, water, 0, surface, 3)
x = p.render(38)
y = p.render(56)
assert abs(base - x).mean() > 0.01 and abs(y - x).mean() > 0.01
assert abs(y - p.render(56, 焦散强度=0)).mean() > 0.004
identity = p.render(56, 折射率=1, 焦散强度=100)
assert abs(base - identity).mean() < 0.002
tiled = p.render(56, 底部缩放=50, 底部重复模式=2)
assert abs(tiled - base).mean() > 0.025
references.choose(s, p.row.obj, water, 2, terrain)
sky = p.render(56, 水面不透明度=100, 天空强度=100, 会聚=0)
print(
    "sky",
    np.max(abs(sky[4:-4, 4:-4] - wall_ref[4:-4, 4:-4])),
    np.max(abs(sky[4:-4, 4:-4, 0] - wall[4:-4, 4:-4])),
    flush=True,
)
assert np.max(abs(sky[4:-4, 4:-4] - wall_ref[4:-4, 4:-4])) < 0.012
p.clear()
p.row = s.bae.layers[surface]
p.clear()
assert not any(paintdata.bank(n.node_tree) for n in materials.effects(p.row.obj))
p.finish("water")
