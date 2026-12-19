"""A flow gradient steers bubbles. Check collisions, appearance, seek and local time."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from geometry_probe import GeometryProbe

from blender_ae import dynamics, engine, warp
from blender_ae.timing import Span

p = GeometryProbe("foam", 256, 144, 5)
s = p.scene
ctrl = p.image(p.x, p.x, p.x)
ctrl.obj.name = "上坡"
ctrl.obj.location.x = -50
red = engine.create(s, "SOLID", "蓝图", color=(0.1, 0.31, 0.99, 1.0))
red.obj.location.x = -50
p.row = engine.create(s, "SOLID")
m = p.effect(
    "E16.14",
    初始速度=0,
    风速=0,
    湍流=0,
    排斥力=0,
    生成器点=(0, 0),
    黏度=0,
    生成率=1,
    强度=100,
    大小=0.24,
    大小差异=0,
    **{"生成器 X 大小": 0, "生成器 Y 大小": 0},
)


def centers(t):
    s.frame_set(t)
    assert not p.row.obj.get("bae_sim_error")
    return np.array([v.co[:] for v in warp.data_object(m.node_group).data.vertices])


assert abs(centers(29)).max() < 0.001 and len(centers(29)) == 30
p.set(流动图="上坡", 流动图陡度=10)
x = centers(29)
print("flow", x[:3], flush=True)
assert abs(x[0, 0] + 0.516) < 0.003 and x[:, 1].max() < 0.001
p.set(流动图="无", 排斥力=100)
pushed = centers(27)
assert np.ptp(pushed[:, 0]) > 0.35
p.set(
    生成率=3,
    生成器点=(0, -1.75),
    初始速度=1.6,
    风速=0.12,
    风向=90,
    湍流=0.9,
    大小=0.18,
    大小差异=0.12,
    **{"生成器 X 大小": 4.6, "生成器 Y 大小": 0.65},
)
a = p.frame("foam-render", 44)
print("bubbles", a[..., 3].mean(), flush=True)
assert 0.02 < a[..., 3].mean() < 0.4
p.frame("foam-old", 121)
b = p.frame("foam-rewind", 44)
assert abs(a - b).mean() < 0.001
dynamics.clear()
before = Span.read(p.row)
engine.change_span(s, p.row, before.retime(200))
assert abs(a - p.frame("foam-stretch", 88)).mean() < 0.002
engine.change_span(s, p.row, before)
env = p.frame("foam-env", 44, 环境贴图="蓝图", 反射强度=100)
assert abs(env - a).mean() > 0.01
custom = p.frame("foam-custom", 44, 气泡纹理="用户定义", 气泡纹理图层="蓝图")
keep = custom[..., 3] > 0.95
assert keep.mean() > 0.03 and abs(custom[keep, :3] - (0.1, 0.31, 0.99)).mean() < 0.01
draft = p.frame("foam-draft", 44, 视图=3, 流动图="上坡")
print("draft", draft[..., 3].mean(), draft[:, 239:, 0].mean(), flush=True)
assert draft[..., 3].mean() > 0.99 and draft[:, 239:, 0].mean() > 0.84
p.set(视图=1, 气泡纹理=1, 混合模式=2, 气泡方向=2, 模拟质量=2)
assert p.frame("foam-solid", 38)[..., 3].mean() > 0.04
clone = engine.duplicate(s, p.row)
assert warp.data_object(clone.obj.modifiers[m.name].node_group) != warp.data_object(m.node_group)
engine.delete(s, clone)
p.remove()
p.finish("foam")
