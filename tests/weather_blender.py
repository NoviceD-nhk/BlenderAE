"""Layer-local weather, occlusion, motion and independent subgroups in EEVEE."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import engine, materials

p = FrameProbe("weather", 224, 128, 4)
s = p.scene
p.image(0.1 + p.x * 0.6, 0.22 + p.y * 0.5, 0.1 + 0.4 * p.checks)
base = p.render()


def kernels(n):
    return {
        k.node_tree
        for k in n.node_tree.nodes
        if getattr(k, "node_tree", None) and k.node_tree.get("bae_iteration")
    }


def apply(code, **settings):
    s.frame_set(0)
    fx = p.add(code, **settings)
    assert all(all(link.is_valid for link in group.links) for group in kernels(fx))
    assert len(kernels(fx)) == 1
    return fx


for code, label in (("E16.10", "雨滴数量"), ("E16.12", "雪花数量")):
    fx = apply(code, 大小=6.0, **{label: 300.0})
    first = p.render(1, 与原始图像合成=False)
    second = p.render(17)
    print(code, "separate", first[..., 3].mean(), abs(first - second).mean(), flush=True)
    assert 0.008 < first[..., 3].mean() < 0.5
    assert abs(first - second).mean() > 0.005
    assert np.max(abs(p.render(1) - first)) < 0.015
    assert p.render(1, **{label: 0})[..., 3].max() == 0
    assert p.render(1, **{label: 300, "大小": 0})[..., 3].max() == 0
    bottom = p.render(1, 大小=6.0, 地面高度=50.0)
    assert bottom[:60, :, 3].max() < 0.01 and bottom[68:, :, 3].mean() > 0.01
    behind = p.render(1, 地面高度=0, 与原始图像合成=True, 嵌入深度=0)
    front = p.render(1, 嵌入深度=100)
    assert abs(behind - base).mean() < 0.002 and abs(behind - front).mean() > 0.003
    assert abs(front - p.render(1, 随机种子=81)).mean() > 0.003
    if code == "E16.10":
        # 30 px/s over 10 frames at 30 fps. No wind, depth or variation.
        p.params(与原始图像合成=False, 场景深度=0, 风力=0, 速度=30, 扩散=0, 雨滴数量=240)
        a = p.render(0)[..., 3]
        b = p.render(10)[..., 3]
        errors = [abs(a[d:] - b[:-d]).mean() for d in range(6, 15)]
        print("fall", errors, flush=True)
        assert 8 <= 6 + np.argmin(errors) <= 12
    clone = engine.duplicate(s, p.row)
    copied = materials.effects(clone.obj)[0]
    assert kernels(copied).isdisjoint(kernels(fx)) and len(kernels(copied)) == 1
    name = next(iter(kernels(copied))).name
    materials.change(clone.obj, copied["bae_fx"], "delete")
    assert name not in bpy.data.node_groups
    engine.delete(s, clone)
    p.clear()
    assert abs(base - p.render()).mean() < 0.002

apply("E16.03", 气泡大小=17, 气泡数量=75, 摆动幅度=0)
a = p.render(0, 着色类型=1)
b = p.render(15, 着色类型=1)
assert 0.04 < a[..., 3].mean() < 0.6 and abs(a - b).mean() > 0.02
assert p.render(0, 着色类型=4)[..., 3].mean() < a[..., 3].mean() * 0.55
assert p.render(10, 气泡数量=0)[..., 3].max() == 0
assert abs(p.render(10, 与原始图像合成=True) - base).mean() < 0.002
p.clear()

apply("E16.04", 滴落速率=12)
a = p.render(1)
b = p.render(13)
assert abs(a - b).mean() > 0.002 and abs(b - base).mean() > 0.001
assert abs(p.render(1, 波纹高度=0) - base).mean() < 0.002
assert abs(p.render(1, 波纹高度=0.8, 滴落速率=0) - base).mean() < 0.002
p.clear()

apply("E16.13", 网格间距=10, 大小=48)
a = p.render(0)
b = p.render(20)
assert 0.02 < a[..., 3].mean() < 0.7 and abs(a - b).mean() > 0.01
assert abs(p.render(0, 相位=2 / 3) - b).mean() < 0.003
assert abs(p.render(10, 速度=-2, 相位=4 / 3) - b).mean() < 0.003
assert abs(p.render(10, 与原始图像混合=100) - base).mean() < 0.002
p.clear()
p.finish("weather")
