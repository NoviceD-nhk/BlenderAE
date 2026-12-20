"""Check path length, source masks, shape interpolation and the two-edge matte."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import deform, materials, paths

p = FrameProbe("maskfx", 160, 100, 4)
p.image()
w, h = p.row.obj["bae_size"]


def xy(x, y):
    return (w * (x / 160 - 0.5), h * (y / 100 - 0.5))


def box(l, r, b, t):
    pts = [xy(l, b), xy(r, b), xy(r, t), xy(l, t)]
    n = deform.mask(p.row, pts)
    paths.socket(n, paths.selected(n), "模式").default_value = 1
    return n


def remove():
    p.clear()
    deform.remove(p.row, "ALL_MASKS")


p.add("E09.23", 绘画样式=2, 结束=50, 画笔大小=3, 画笔硬度=100)
assert p.render()[..., 3].max() < 0.01
deform.mask(p.row, [xy(10, 25), xy(110, 25), xy(110, 65)], closed=False)
a = p.render()
assert a[25, 76, :3].min() > 0.9
p.params(描边颜色=(1, 0, 0, 1))
assert p.render()[25, 76, 1] < 0.01
assert a[25, 76, 3] > 0.97 and a[25, 85, 3] < 0.02 and a[33, 110, 3] < 0.02
b = p.render(结束=100)
assert b[49, 110, 3] > 0.96
deform.mask(p.row, [xy(12, 70), xy(82, 70)], closed=False)
c = p.render()
assert c[70, 47, 3] > 0.9


def select(label, option):
    ch = next(ch for tag, ch in materials.controls(p.row.obj) if ch.label == label)
    ch.set(0, ch.choices.index(option) + 1)


select("路径", "蒙版 2")
d = p.render()
assert d[25, 76, 3] < 0.02 and d[70, 47, 3] > 0.9
p.add("E02.00")
e = p.render()
assert e[25, 76, 3] < 0.03 and e[70, 47, 3] > 0.15
remove()

n = box(25, 130, 17, 83)
p.add("E09.22", 摆动类型=1)
a = p.render()
assert 0.03 < a[..., 3].mean() < 0.60 and a[:10, :, 3].max() < 0.02
assert abs(a - p.render(30)).mean() < 0.002
assert abs(a - p.render(30, 摆动类型=3)).mean() > 0.015
p.clear()
fx = p.add("E09.24", 混合模式=4)
remote = next(n.node_tree for n in fx.node_tree.nodes if n.get("bae_remote") == 0)
assert not any(
    n.type == "GROUP" and n.node_tree == deform.mask_node(p.row.obj).node_tree for n in remote.nodes
)
assert not remote.animation_data or not remote.animation_data.drivers
a = p.render()
assert 0.001 < a[..., 3].mean() < 0.1 and a[39:61, 45:105, 3].max() < 0.01
assert abs(a - p.render(旋转=18)).mean() > 0.006
remove()

box(10, 150, 6, 94)
box(37, 64, 32, 68)
p.add("E07.29", 蒙版位移=(*xy(111, 50), 0))
base = p.render()
a = p.render(百分比=100)
assert a[50, 81, 0] < base[50, 81, 0] - 0.065 and abs(base[50, 6, 0] - a[50, 6, 0]) < 0.02
p.clear()
box(70, 104, 29, 71)
p.add("E07.26", 百分比=100)
a = p.render()
assert abs(a[50, 86, 0] - base[50, 50, 0]) < 0.035
assert abs(base[50, 6, 0] - a[50, 6, 0]) < 0.02
remove()

p.image(p.x > 0.5, p.x <= 0.5, 0)
box(88, 137, 18, 82)
box(65, 151, 4, 96)
p.add("E11.06")
a = p.render()
assert a[50, 83, 3] > 0.97 and a[50, 77, 3] < 0.02
b = p.render(反转提取=True)
assert b[50, 83, 3] < 0.02 and b[50, 77, 3] > 0.97
remove()
p.finish("maskfx")
