# SPDX-License-Identifier: GPL-3.0-or-later
"""The eleven views, linked biases, screen processing, masks and crops."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import numpy as np
from frame_probe import FrameProbe

from blender_ae import catalog, engine, fx_clip, keylight, materials, paths

p = FrameProbe("keylight", 96, 64, 3)
s = p.scene
samples = np.array(
    [
        [0, 1, 0],
        [0.1, 0.6, 0.3],
        [0.3, 0.6, 0.1],
        [0.4, 0.3, 0.1],
        [0.5, 0.4, 0.2],
        [0.5, 0.5, 0.5],
        [0.1, 1, 0.1],
        [0.5, 0.2, 1],
    ]
)
p.image(*samples.repeat(12, axis=0).T)


def close(x, y, tol=0.018):
    assert np.allclose(x, y, atol=tol), (x, y)


def take(i, **kw):
    return p.render(视图=i, **kw)[32, 5::12]


green = (0, 1, 0, 1)
neutral = (0.5, 0.5, 0.5, 1)
for adj in (False, True):
    r = engine.create(s, "ADJUST") if adj else p.row
    n = p.fx = catalog.apply(s, r, "E11.08")
    print("ADJUST", adj, flush=True)
    props = {c.label: c for k, c in materials.controls(r.obj)}
    assert not materials.edited(n) and not props["视图"].keyable
    assert len(props) == (50 if adj else 56), props.keys()
    assert props["视图"].choices == keylight.VIEW
    assert props["视图"].values() == [11]
    close(take(11)[:, :3], samples)
    p.params(屏幕颜色=green)
    for balance, alpha in [(0, 0.7), (100, 0.5), (50, 0.6)]:
        matte = take(5, 屏幕平衡=balance)
        close(matte[1:3, :3], alpha)
        close(matte[[0, 3, 5], :3], [[0] * 3, [1] * 3, [1] * 3])
    src = take(1)
    close(src[:, :3], samples)
    close(take(2), 1)
    close(take(3), src)
    close(take(4)[1, 0], 0.96)
    close(take(6)[:, :3], 0)
    close(take(7)[:, :3], 0)
    close(take(8)[:, 0], matte[:, 0])
    close(take(9)[1:3, :3], 0.5)
    result = take(10)
    close(result[1:, :3], samples[1:])
    close(result[:, 3], matte[:, 0])
    color = take(11)
    close(color[1, :3], np.array([0.1, 0.2, 0.3]) / 0.6)
    close(color[:, 3], result[:, 3])
    close(take(9, 剪切黑色=20)[1, :3], [0, 1, 0])
    close(take(8, 剪切白色=60)[1, :3], 1.0)
    close(take(5, 剪切黑色=0, 剪切白色=100, 屏幕增益=150)[1, 0], 0.4)
    close(take(5, 屏幕增益=100, 阿尔法偏差=(0.3, 0.6, 0.3, 1))[1, 0], 0.6)
    assert abs(take(5, 锁定两种偏差=False)[1, 0] - 0.6) > 0.15
    v = take(3, 锁定两种偏差=True, 启用颜色校正=True, 饱和度=0)
    close(v[:, 0], v[:, 1])
    close(v[:, 0], v[:, 2])
    v = take(1, 左=40, 边缘颜色=(1, 0.1, 0.8, 1))
    close(v[:3, :3], [1, 0.1, 0.8])
    close(v[-3:, :3], samples[-3:])
    v = take(1, **{"X 方法": 4})
    assert not np.allclose(v[0, :3], [1, 0.1, 0.8])
    fx_clip.reset(n)
    close(take(11)[:, :3], samples)
    materials.change(r.obj, n["bae_fx"], "delete")
    if adj:
        engine.delete(s, r)


def rect(x1, x2):
    w, h = p.row.obj["bae_size"]
    return [((x - 0.5) * w, (y - 0.5) * h) for x, y in [(x1, 0.15), (x2, 0.15), (x2, 0.85), (x1, 0.85)]]


m = paths.append(p.row, rect(0.01, 0.21))
paths.socket(m, 0, "模式").default_value = 1
m = paths.append(p.row, rect(0.36, 0.65))
paths.socket(m, 1, "模式").default_value = 1
n = p.add("E11.08", 屏幕颜色=green)
options = {v.label: v for _, v in paths.controls(p.row.obj, n)}
options["内部蒙版"].set(0, 2)
options["外部蒙版"].set(0, 3)
close(take(6)[[0, 3], 0], [1, 0])
close(take(7)[[0, 3], 0], [0, 1])
close(take(8)[[0, 3], 0], [1, 0])
close(take(9)[[0, 3], :3], [[0, 0, 1], [0.35, 0, 0]])
close(take(11)[0], [0, 1, 0, 1])
v = take(11, 内部替换方法=3, 内部替换颜色=(0, 0, 1, 1))
close(v[0], [0, 0, 1, 1])
assert fx_clip.reset(n)
materials.rewire(p.row.obj, materials.effects(p.row.obj))
assert all(ch.values() == [1] for _, ch in paths.controls(p.row.obj, n))
close(take(6)[:, :3], 0)
close(take(7)[:, :3], 0)
p.clear()
paths.remove(p.row, True)
p.image(0.2, 0.8, 0.2)
n = p.add("E11.08", 屏幕颜色=green)
close(take(11)[3, 3], 0.4)
p.params(视图=10)
j = p.add("E11.08", 屏幕颜色=green)
close(take(11)[3, 3], 0.16)
close(take(11, 来源阿尔法=2)[3, 3], 0.4)
p.clear()
p.image(p.disc, 1 - p.disc, np.zeros_like(p.disc))
p.add("E11.08", 屏幕颜色=green, 视图=5)
a = p.render()[:, :, 0]
b = p.render(**{"屏幕收缩/扩展": 4})[:, :, 0]
c = p.render(**{"屏幕收缩/扩展": -4})[:, :, 0]
z = p.render(屏幕柔和度=4, **{"屏幕收缩/扩展": 0})[:, :, 0]
print("area", a.sum(), b.sum(), c.sum(), flush=True)
assert b.sum() > a.sum() + 180 > c.sum() + 360
assert ((z > 0.05) & (z < 0.95)).sum() > ((a > 0.05) & (a < 0.95)).sum() * 1.5
p.finish("keylight")
