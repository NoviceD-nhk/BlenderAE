"""Verify native particle geometry, emission sampling, motion, floor and reflected colour."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from geometry_probe import GeometryProbe

from blender_ae import emit, engine, particles, warp
from blender_ae.timing import Span

p = GeometryProbe("particle", 256, 144, 4)
s = p.scene


def emitted(t):
    s.frame_set(t)
    mesh = warp.data_object(p.mod.node_group).data
    data = np.empty((len(mesh.vertices), 3), np.float32)
    mesh.vertices.foreach_get("co", data.ravel())
    assert not p.row.obj.get("bae_sim_error")
    return data


def keys(label, seq):
    ch = p.controls()[label]
    for t, v in seq:
        ch.set(0, v)
        ch.insert(t, 0)
    for k in ch.fcurves()[0].keyframe_points:
        k.interpolation = "CONSTANT"


p.image(p.x, 0.22, 1 - p.x, alpha=(p.x < 0.5))
p.effect("E16.07", 出生率=60, 寿命=2, 速度=0, 重力=0, **{"半径 X": 4.0, "半径 Y": 2.0})
assert not p.controls()["寿命"].keyable
assert len(p.points(0)) == 0
assert len(p.points(30)) == 60 * 4, len(p.points(30))
p.set(粒子类型="星形", 出生大小=0.33, 死亡大小=0.33, 颜色贴图="保持源颜色")
assert len(p.points(30)) == 60 * 8
a = p.frame("particle-all", 30)
assert a[:, 145:, 3].mean() > 0.005
half = p.frame("particle-half", 30, **{"继承源 Alpha": 1})
keep = half[..., 3] > 0.9
print("masked", keep.mean(), half[:, 145:, 3].mean(), half[keep].mean(axis=0), flush=True)
assert half[:, 145:, 3].mean() < 0.001
assert abs(half[..., 1][keep] - 0.22).mean() < 0.005
assert abs(half[..., 0][keep] - p.x[keep]).mean() < 0.025
p.set(**{"继承源 Alpha": 0, "半径 X": 0, "半径 Y": 0, "动画": "定向等速", "方向": 90, "附加": 0})
keys("速度", [(0, 2), (15, 0)])
keys("出生率", [(0, 60), (15, 30), (30, 0)])
e = emitted(30)
print("cohorts", len(e), e[:2], e[-2:], flush=True)
assert len(e) == 45 and e[:30, 0].min() > 0.99 and abs(e[30:, 0]).max() < 0.001
assert np.allclose(e[:30, 0], (1 - (np.arange(30) + 0.5) / 60) * 2, atol=1.0e-4)
p.set(粒子类型="着色球体", 颜色贴图="出生到死亡")
before = p.frame("particle-cohorts", 30)
assert np.allclose(e, emitted(30))
assert len(emitted(95)) == 0
assert np.allclose(e, emitted(30))
original = Span.read(p.row)
engine.change_span(s, p.row, original.retime(200))
assert np.allclose(e, emitted(60))
assert abs(p.frame("particle-retimed", 60) - before).mean() < 0.001
engine.change_span(s, p.row, original)
p.remove()

p.image()
m = p.effect("E16.08", 出生率=90, 重力=0, 速度=3, 寿命=2)
assert np.ptp(emitted(30)[:, 2]) > 2.0
assert len(p.points(30)) == 90 * 42
world = p.frame("particle-world", 30)
assert world[..., 3].mean() > 0.006
p.set(
    动画="方向轴", 方向=90, 速度=1, 附加=0, 重力=4, 地板高度=-0.5, **{"半径 X": 0, "半径 Y": 0, "半径 Z": 0}
)
assert abs(emitted(30)[0, 1] + 2) < 0.03
p.set(地板="冰面滑行")
ice = emitted(30)
assert abs(ice[0, 1] + 0.5) < 0.001 and ice[0, 0] > 0.95
p.set(地板="黏住")
glue = emitted(30)
assert abs(glue[0, 0] - 0.5) < 0.002
p.set(地板="反弹", 反弹量=100, 反弹随机量=0)
assert abs(emitted(30)[0, 1]) < 0.003
p.set(
    地板="忽略",
    重力=0,
    速度=0,
    粒子类型="带纹理的正方形",
    大小差异=0,
    旋转速度=0,
    出生大小=3,
    死亡大小=3,
    出生率=1,
)
ref = engine.create(s, "SOLID", "图像纹理", color=(0.22, 0.56, 0.91, 1.0))
ref.obj.location.x = 50
tex = p.frame("particle-texture", 30, 纹理图层="图像纹理")
print("texture", tex[72, 128], flush=True)
assert abs(tex[72, 128, :3] - (0.22, 0.56, 0.91)).max() < 0.01
p.set(纹理图层="本图层")
sizes = [4, 8, 42, 3, 4, 8, 4, 20]
for i, form in enumerate(particles.FORMS):
    p.set(粒子类型=i + 1)
    n = len(p.points(30))
    assert n == sizes[form], (particles.TYPES[i], n)
for t in emit.WORLD:
    p.set(动画=t, 速度=2.5, 出生率=15, 附加=23)
    assert np.isfinite(p.points(29)).all()
clone = engine.duplicate(s, p.row)
assert warp.data_object(clone.obj.modifiers[m.name].node_group) != warp.data_object(m.node_group)
engine.delete(s, clone)
p.remove()

p.effect("E16.06", 出生率=20, 出生大小=0.24, 死亡大小=0.34, 影响贴图=5, 网格精度=170)
empty = p.frame("particle-liquid-0", 0)
assert empty[..., 3].max() < 0.001
a = p.frame("particle-liquid", 29)
b = p.frame("particle-flow", 41)
print("liquid", a[..., 3].mean(), abs(a - b).mean(), flush=True)
assert 0.013 < a[..., 3].mean() < 0.35 and abs(a - b).mean() > 0.015
assert np.ptp(p.points(28)[:, 2]) > 0.2
assert abs(p.frame("particle-return", 29) - a).mean() < 0.003
p.set(网格精度=100, 重力=0, 速度=0, **{"半径 X": 0, "半径 Y": 0})
together = p.frame("particle-fused", 29)
assert together[..., 3].mean() < 0.016
p.remove()
p.finish("particles")
