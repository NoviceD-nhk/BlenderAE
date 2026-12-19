"""A closed pen path as a wall, four particle generators and two kinds of maps."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from geometry_probe import GeometryProbe

from blender_ae import dynamics, engine, paths, warp
from blender_ae.timing import Span

p = GeometryProbe("play", 240, 144, 4)
s = p.scene
ring = (p.x - 0.5) ** 2 + (0.6 * (p.y - 0.5)) ** 2
mat = p.image(0.29, p.x, 0.81, alpha=((ring > 0.012) & (ring < 0.05)))
mat.obj.name = "圆环"
mat.obj.location.x = 40
pic = engine.create(s, "SOLID", "蓝色", color=(0.1, 0.2, 1.0, 1.0))
pic.obj.location.x = -40
letters = engine.create(s, "TEXT", "文字样本", text="ABCD")
letters.obj.location.x = -45
text = letters.obj.data
p.row = engine.create(s, "SOLID")
m = p.effect("E16.15", 方向随机范围=0, 速度随机范围=0, 力=0, 速度=48, 每秒粒子数=30, 粒子半径=3)


def pts(t):
    s.frame_set(t)
    assert not p.row.obj.get("bae_sim_error")
    return np.asarray([tuple(v.co) for v in warp.data_object(m.node_group).data.vertices])


assert len(pts(30)) == 31 and abs(pts(30)[0, 1] - 2.0) < 0.001
mask = paths.append(p.row, [(-2.0, -1.6), (2.0, -1.6), (2.0, 1.02), (-2.0, 1.02)])
mask.inputs["模式"].default_value = 1
assert p.controls()["边界"].choices == ("无", "蒙版 1")
p.set(边界="蒙版 1", 弹性=100)
a = pts(30)
print("wall", a[:, 1].max(), a[0], flush=True)
assert abs(a[0, 1] - 0.04) < 0.002 and a[:, 1].max() < 1.021
p.set(边界=1, 粒子半径=4, 新粒子半径=2, 爆炸年龄=0.4, 爆炸速度分散=55)
assert 80 < len(pts(30)) < 96
x = p.frame("play-explode", 30)
assert x[..., 3].mean() > 0.014
p.set(新粒子半径=0, 每秒粒子数=0, 水平粒子数=4, 垂直粒子数=2, 高度=60, 宽度=144, 网格粒子半径=10)
assert len(pts(0)) == 8 and len(pts(3)) == 32
dots = p.frame("play-grid")
assert abs(dots[..., 3].mean() - 0.071) < 0.005
p.set(文字图层="文字样本", 文字影响="网格", 网格粒子半径=19)
word = p.frame("play-word")
print("word", word[..., 3].mean(), len(p.points()), flush=True)
assert 0.008 < word[..., 3].mean() < 0.21
reverse = p.frame("play-reverse", 文字顺序="从右到左")
assert abs(word - reverse).mean() > 0.01
text.body = "EEEE"
assert abs(word - p.frame("play-e")).mean() > 0.008
p.set(文字图层="无", 粒子贴图图层="蓝色", 网格粒子半径=10)
squares = p.frame("play-tex")
inside = squares[..., 3] > 0.99
assert abs(squares[..., 3].mean() - 0.09259) < 0.005
assert abs(squares[inside, :3] - (0.1, 0.2, 1.0)).mean() < 0.005
p.set(粒子贴图图层="无", 水平粒子数=0, 垂直粒子数=0, 爆炸图层="圆环", 图层新粒子半径=2, 图层速度分散=0)
r = p.frame("play-ring")
assert r[50:94, 112:128, 3].max() < 0.01 and r[72, 153:163, 3].mean() > 0.5
p.set(爆炸图层="无", 每秒粒子数=30, 速度=15, 方向=90, 粒子半径=6, 炮口颜色=(0.7, 0.38, 0.1))
p.set(临时属性图层="蓝色", 临时蓝映射到="蓝色", 临时红映射到="红色")
temporary = p.frame("play-map", 25)
assert temporary[72, 125, 2] > 0.99
p.set(临时属性图层="无", 持久属性图层="蓝色", 持久蓝映射到="蓝色", 持久红映射到="红色")
permanent = p.frame("play-permanent", 25)
assert permanent[72, 130, 2] > 0.99
p.set(持久属性图层="无", 速度=50, 方向随机范围=160, 排斥力=73, 作用半径=45, 力=40)
out = p.frame("play-flow", 40)
p.frame("play-later", 95)
assert abs(out - p.frame("play-rewind", 40)).mean() < 0.001
dynamics.clear()
before = Span.read(p.row)
engine.change_span(s, p.row, before.retime(200))
assert abs(out - p.frame("play-stretch", 80)).mean() < 0.002
p.remove()
p.finish("playground")
