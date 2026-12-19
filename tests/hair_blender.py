"""Root-space masking, mass, gradient direction and colour on actual filaments."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from geometry_probe import GeometryProbe

from blender_ae import paths

p = GeometryProbe("hairs", 256, 144, 5)
s = p.scene
pic = p.image(p.x, p.x, p.x)
pic.obj.name = "坡度"
pic.obj.location.x = 45
p.row = None
p.image(p.x, 0.28, 1 - p.x, alpha=p.disc)
p.effect(
    "E16.05",
    密度=14,
    长度=26,
    贴图图层="坡度",
    贴图强度=400,
    毛发颜色=(1.0, 0.1, 0.0),
    颜色继承=100,
    重量=0,
    添加杂色=0,
    环境光=100,
    漫反射=0,
    镜面反射=0,
)
assert len([ch for ch in p.controls().values() if ch.choices]) == 2
points = p.points().reshape(-1, 9, 4, 3).mean(axis=2)
dist = points[:, -1] - points[:, 0]
print("directions", len(points), dist.mean(axis=0), flush=True)
assert dist[:, 0].mean() < -0.6
assert abs(dist[:, 1]).mean() < 0.005
assert np.mean(abs(np.linalg.norm(dist, axis=1) - 10 * 26 / 256)) < 0.005
a = p.frame("hair-map")
keep = a[..., 3] > 0.92
print("opacity", keep.mean(), a[..., 3].mean(), flush=True)
assert 0.045 < keep.mean() < 0.36
assert abs(a[..., 1][keep].mean() - 0.28) < 0.02
assert a[:, :30, 3].mean() < 0.01 and a[:, -30:, 3].mean() < 0.01
b = p.frame("hair-red", 颜色继承=0)
assert b[..., 0][keep].mean() > 0.99 and b[..., 2][keep].max() < 0.02
c = p.frame("hair-wet", 重量=240, 添加杂色=54, 灯光方向=70, 漫反射=25)
assert abs(b - c).mean() > 0.06
p.set(重量=100, 恒定质量=1, 添加杂色=0)


def angle(length, constant):
    p.set(长度=length, 恒定质量=constant)
    points = p.points().reshape(-1, 9, 4, 3).mean(axis=2)
    return (points[:, -1, 1] - points[:, 0, 1]).mean() / length


assert abs(angle(18, True) - angle(58, True)) < 0.0001
assert angle(18, False) > angle(58, False) + 0.0075
p.set(重量=0, 长度=24, 添加杂色=10, 贴图强度=10)
before = p.frame("hair-both")
paths.append(p.row, [(-5, -2.7), (0, -2.7), (0, 2.7), (-5, 2.7)])
after = p.frame("hair-mask")
print("mask", before[:, 148:, 3].mean(), after[:, 148:, 3].mean(), flush=True)
assert after[:, 148:, 3].mean() < 0.001 and before[:, 148:, 3].mean() > 0.02
assert abs(before[:, :110] - after[:, :110]).mean() < 0.002
assert p.frame("hair-transparent", 毛发不透明度=0)[..., 3].max() < 0.005
p.remove()
p.finish("hair")
