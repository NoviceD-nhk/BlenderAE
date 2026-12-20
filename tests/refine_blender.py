# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the hard and soft edge controls on local, adjustment and retimed sources."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import catalog, compositions, engine, materials
from blender_ae.timing import Span

p = FrameProbe("refine", 120, 64, 2)
s = p.scene
x = p.x
a = np.clip((x - 0.45) * 10.0, 0, 1)
p.image(0.95 * a * a, a * (1 - 0.8 * a), 0.15 * a, a)


def controls(n, visible=False):
    return {ch.label: ch for tag, ch in materials.fx_controls(n, shown=visible)}


def close(a, b, tol=0.026):
    assert np.allclose(a, b, atol=tol), np.max(np.abs(a - b))


for code in ["E12.02", "E12.03"]:
    soft = code == "E12.03"
    previous = None
    for adj in [False, True]:
        row = engine.create(s, "ADJUST") if adj else p.row
        p.fx = n = catalog.apply(s, row, code)
        fields = controls(n)
        print(code, adj, len(fields), len(n.node_tree.nodes), flush=True)
        assert len(fields) == (18 if soft else 13)
        assert not materials.edited(n)
        assert all(l.is_valid for l in n.node_tree.links)
        assert fields["羽化"].values() == [0 if soft else 2]
        assert fields["对比度"].values() == [0 if soft else 80]
        assert fields["减少震颤"].values() == [50]
        assert fields["每帧样本"].integer
        assert not fields["净化边缘颜色"].keyable
        assert ("快门角度" in controls(n, True)) != soft
        normal = p.render()
        if previous is not None:
            close(previous[32, :, 3], normal[32, :, 3], 0.06)
        previous = normal
        mask = p.render(查看地图=True)
        close(mask[1:-1, 1:-1, 3], 1)
        close(mask[:, :, :2], mask[:, :, 1:3])
        assert mask[32, 59, 0] > 0.15 and mask[32, 90, 0] < 0.02
        expand = p.render(查看地图=False, 对比度=0, 羽化=0, 移动边缘=60, 净化边缘颜色=False)
        contract = p.render(移动边缘=-60)
        assert "查看地图" not in controls(n, True)
        assert expand[..., 3].sum() > a.sum() + 70 and contract[..., 3].sum() < a.sum() - 70
        base = p.render(移动边缘=0)
        feather = p.render(羽化=10)
        assert feather[32, 53, 3] > base[32, 53, 3] + 0.05
        hard = p.render(羽化=0, 对比度=93)
        assert hard[32, 62, 3] > base[32, 62, 3] + 0.16
        fixed = p.render(对比度=0, 净化边缘颜色=True, 增大半径=7)
        assert fixed[32, 59, 0] > base[32, 59, 0] + 0.2
        close(fixed[..., 3], base[..., 3])
        close(p.render(数量=0)[32, 59], base[32, 59])
        if soft:
            assert fields["震颤减少"].choices[2] == "更详细"
            small = p.render(其他边缘半径=2, 查看边缘区域=True)
            big = p.render(其他边缘半径=17)
            close(big[1:-1, 1:-1, 3], 1.0)
            assert big[:, :, 0].sum() > small[:, :, 0].sum() + 800
            raw = p.render(计算边缘细节=False)
            close(raw[32, 1:-1, 3], a[32, 1:-1])
            assert "查看边缘区域" not in controls(n, True)
            assert p.render(平滑=20)[32, 53, 3] > 0.05
        if adj:
            engine.delete(s, row)
        else:
            p.clear()
engine.delete(s, p.row)
r = engine.create(s, "SOLID", "边缘抖动", size=(8, 4), duration=20, color=(0.4, 0.3, 0.1, 1))
for f, a in [(0, 0.8), (1, 0.8), (2, 0.22), (3, 0.8), (4, 0.8), (5, 0.2), (6, 0.2)]:
    r.obj.color[3] = a
    r.obj.keyframe_insert("color", index=3, frame=f)
s.frame_set(0)
p.row = compositions.nest(s, "变透明")
engine.change_span(s, p.row, Span.read(p.row).retime(200))
for code, toggle in [("E12.02", "使用运动模糊"), ("E12.03", "更多运动模糊")]:
    n = p.add(code)
    p.params(**{toggle: False}, 净化边缘颜色=False, 羽化=0, 对比度=0, 减少震颤=0)
    if code == "E12.03":
        p.params(震颤减少=3)
    raw = p.render(4)[32, 60, 3]
    calm = p.render(4, 减少震颤=100)[32, 60, 3]
    print(code, "steady", raw, calm, flush=True)
    close(raw, 0.22)
    assert calm > raw + 0.28
    p.params(减少震颤=0)
    steady = p.render(8)[32, 60, 3]
    blur = p.render(8, **{toggle: True}, 快门角度=500, 每帧样本=2)[32, 60, 3]
    dense = p.render(8, 每帧样本=128)[32, 60, 3]
    quality = p.render(8, 较高品质=True)[32, 60, 3]
    print("shutter", steady, blur, dense, quality, flush=True)
    assert blur + 0.03 < dense < quality - 0.02 < steady - 0.025
    close(p.render(8, 快门角度=3)[32, 60, 3], steady)
    p.clear()
p.finish("refine")
