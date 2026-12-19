"""Exercise local-space generators, control points and procedural backdrops."""

import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

p = FrameProbe("generators", 160, 96, 3)
p.image()
base = p.render()
p.add("E09.01", 闪电类型=2)
a = p.render()
assert 0.01 < a[..., 3].mean() < 0.65 and abs(a - p.render(10)).mean() < 0.002
b = p.render(10, 传导率状态=2)
assert abs(a - b).mean() > 0.007
c = p.render(在原始图像上合成=True)
assert c[..., 3].mean() > 0.99
p.clear()
p.add("E14.04")
a = p.render()
assert abs(a - p.render(9)).mean() > 0.004
p.clear()
p.add("E09.16")
a = p.render()
assert a[48, 80, :3].max() < 0.01 and a[5, 5, :3].max() > 0.1
assert abs(a - p.render(设置选项=5)).mean() > 0.03
p.clear()
assert not any(n.get("bae_iteration") for n in bpy.data.node_groups)
for code, param in (("E09.06", "强度"), ("E09.07", "强度"), ("E09.09", "纹理")):
    p.add(code)
    a = p.render()
    assert abs(base - a).mean() > 0.015 and abs(a - p.render(**{param: 0})).mean() > 0.01, code
    p.clear()
for code in ["P03.%02d" % i for i in (0, 3, 5, 7, 11, 12, 13, 17)] + [
    "P14.05",
    "P14.06",
    "P08.34",
    "P08.35",
]:
    p.scene.frame_set(0)
    p.add(code)
    a = p.render()
    b = p.render(90)
    print(code, a[..., :3].std(), abs(a - b).mean(), flush=True)
    assert abs(a - b).mean() > 0.0001, code
    p.clear()
p.finish("generators")
