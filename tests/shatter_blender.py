"""Blast radius, hold key timing, rigid connected regions and 3D shard geometry."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from geometry_probe import GeometryProbe

from blender_ae import engine, fracture, warp
from blender_ae.timing import Span

for kind in range(1, 6):
    for angle in (0, 27, 68.3):
        data = fracture.polygon_data(fracture.tiles(10, 6, kind, 13, angle, (0.15, -0.87), 15))
        assert abs(data[4].sum() - 60) < 0.0001, (kind, data[4].sum())

p = GeometryProbe("shatter", 240, 144, 4)
s = p.scene
white = (p.x > 0.5).astype(float)
ctrl = p.image(white, white, white)
ctrl.obj.name = "左右"
ctrl.obj.location.x = -30
p.row = None
ring = (p.x - 0.5) ** 2 + (0.6 * (p.y - 0.5)) ** 2
white = ((ring < 0.012) | (ring > 0.05)).astype(float)
mat = p.image(white, white, white)
mat.obj.name = "圆环"
mat.obj.location.x = -30
p.row = None
p.image()
base = p.render()
m = p.effect("E16.16")
mesh = warp.data_object(m.node_group).data


def failure(msg):
    assert not p.row.obj.get("bae_sim_error"), msg


def compare(a, b):
    return abs(a - b).mean()


start = p.frame("shatter-start")
print("start", start.mean(axis=(0, 1)), compare(start, base), flush=True)
assert compare(start, base) < 0.012
animation = p.frame("shatter-motion", 16)
assert compare(animation, base) > 0.045
assert p.points(16)[:, 2].max() > 0.3
static = p.frame("shatter-static", 16, 渲染="未破碎图层")
assert static[57:84, 102:138, 3].max() < 0.01
assert compare(static[:, :32], base[:, :32]) < 0.01
parts = p.frame("shatter-parts", 16, 渲染="碎片")
assert parts[..., 3].mean() < 0.6
grid = p.frame("shatter-grid", 16, 视图="正视线框和力场")
assert grid[..., 3].mean() < 0.4 and (grid[..., 2] - grid[..., 0]).max() > 0.9
failure("view")
p.set(视图=1, 渲染=1, 图案=3, 随机量=0, 翻滚轴=2, 质量差异=0, 重力=0, 挤出深度=0)
nohit = p.frame("shatter-zero", 25, **{"半径 1": 0})
assert compare(nohit, base) < 0.008
v = p.controls()["半径 1"]
for f, x in [(0, 0), (15, 2.8), (20, 0)]:
    v.set(0, x)
    v.insert(f)
for k in v.fcurves()[0].keyframe_points:
    k.interpolation = "CONSTANT"
assert compare(p.frame("shatter-14", 14), base) < 0.008
assert compare(p.frame("shatter-15", 15), base) < 0.008
a = p.frame("shatter-30", 30)
print("released", compare(a, base), flush=True)
assert compare(a, base) > 0.09
assert compare(p.frame("shatter-rewind", 10), base) < 0.008
assert compare(a, p.frame("shatter-30b", 30)) < 0.001
before = Span.read(p.row)
engine.change_span(s, p.row, before.retime(200))
assert compare(p.frame("shatter-stretch", 60), a) < 0.001
engine.change_span(s, p.row, before)
p.set(**{"半径 2": 12, "强度 2": 0, "渲染": 2, "渐变图层": "左右", "碎片阈值": 45})
left = p.frame("shatter-gradient", 24)
assert left[:, :96, 3].mean() > 0.98 and left[:, 144:, 3].mean() < 0.02
right = p.frame("shatter-invert", 24, 反转渐变=1)
assert right[:, :96, 3].mean() < 0.02 and right[:, 144:, 3].mean() > 0.98
assert compare(p.frame("shatter-disabled", 18, 碎片阈值=0), base) < 0.008
shape = p.frame("shatter-ring", 18, 碎片阈值=100, 图案=6, 自定义碎片图="圆环")
failure("shape")
assert shape[72, 120, 3] > 0.99 and shape[72, 160, 3] < 0.01 and shape[72, 209, 3] > 0.99
assert max(v.value for v in mesh.attributes["bae_shatter_id"].data) == 2
p.set(固定白色拼贴=0)
assert p.frame("shatter-empty", 13)[..., 3].max() < 0.01
p.set(固定白色拼贴=1)
clone = engine.duplicate(s, p.row)
assert warp.data_object(clone.obj.modifiers[m.name].node_group).data != mesh
engine.delete(s, clone)
p.remove()
p.finish("shatter")
