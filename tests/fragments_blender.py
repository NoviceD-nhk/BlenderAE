"""Cards use the centre texel. Ball and shard colours follow the original layer."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from geometry_probe import GeometryProbe

from blender_ae import animation, engine, materials
from blender_ae.timing import Span

p = GeometryProbe("pieces", 240, 144, 5)
s = p.scene
a = engine.create(s, "SOLID", "背面", color=(0.13, 0.18, 0.84, 1))
a.obj.location.x = 50
c = np.floor(3 * p.x) * 0.5
ref = p.image(c, c, c)
ref.obj.name = "灰阶"
ref.obj.location.x = 50
p.row = None
p.image()
base = p.render()
m = p.effect("E16.00", 行=2, 列=3, 背面图层="背面")
assert len(p.points()) == 24
front = p.frame("pieces-front")
print("front", abs(front - base).mean(), front.mean(axis=(0, 1)), flush=True)
assert abs(front - base).mean() < 0.005
back = p.frame("pieces-back", **{"Y 旋转偏移": 180})
print("back", back.mean(axis=(0, 1)), flush=True)
assert abs(back[..., :3] - (0.13, 0.18, 0.84)).mean() < 0.01
p.set(**{"Y 旋转偏移": 0, "渐变图层 1": "灰阶", "X 旋转来源": "强度 1"})
pts = p.points()
assert abs(pts[:, 2]).max() > 1.4
assert abs(pts[abs(pts[:, 0]) < 1.68, 2]).min() < 0.0001
mixed = p.frame("pieces-mix")
print("mixed", mixed[:, :60, 3].mean(), mixed[:, 84:156, 3].mean(), flush=True)
assert mixed[:, :60, 3].mean() < 0.18 and mixed[:, 84:156, 3].mean() > 0.99
assert p.row.obj.active_material in set(animation.owners(p.row.obj))
dup = engine.duplicate(s, p.row)
assert dup.obj.active_material != p.row.obj.active_material
assert dup.obj.modifiers[m.name].node_group != m.node_group
assert (
    dup.obj.modifiers[m.name].node_group.nodes["BA.SimMaterial"].inputs["Material"].default_value
    == dup.obj.active_material
)
engine.delete(s, dup)
p.remove()
assert abs(p.frame("pieces-restored") - base).mean() < 0.002

p.image(alpha=(p.x < 0.5) + 0.6 * (p.x >= 0.5))
p.effect("E16.02", 网格间距=12, 滚珠大小=70, 明暗=0)
b = p.frame("pieces-balls")
print("balls", b[:, :120, 3].mean(), b[:, 120:, 3].mean(), flush=True)
assert 0.24 < b[:, :120, 3].mean() < 0.5 and b[:, 120:, 3].max() < 0.01
keep = b[..., 3] > 0.99
assert abs(p.x[keep] - b[..., 0][keep]).mean() < 0.025
a = p.frame("pieces-scatter", 散射=60, 明暗=70, 散射运动=31)
assert a[:, 130:, 3].mean() > 0.01
assert abs(a - p.frame("pieces-motion", 散射运动=96)).mean() > 0.012
p.set(散射=0, 置换=100, 置换属性="球面化")
assert np.ptp(p.points()[:, 2]) > 4
p.remove()
p.image(alpha=p.disc)
base = p.render()
p.effect("E16.09", 力=0, 重力=80, 旋转速度=0, 网格间距=12)
assert not p.controls()["网格间距"].keyable
first = p.frame("pieces-0")
print("first", abs(first - base).mean(), flush=True)
assert abs(first - base).mean() < 0.004
d = p.frame("pieces-fall", 15)
assert abs(d[:120] - base[10:130]).mean() < 0.01
out = p.frame("pieces-shards", 15, 力=65, 旋转速度=129)
assert abs(out - d).mean() > 0.1
before = Span.read(p.row)
engine.change_span(s, p.row, before.retime(200))
assert abs(p.render(30) - out).mean() < 0.001
assert abs(p.frame("pieces-first") - first).mean() < 0.001
assert not materials.effects(p.row.obj)
p.remove()
p.finish("fragments")
