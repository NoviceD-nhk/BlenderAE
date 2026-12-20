# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual EEVEE and compositor Levels pixels, clipped HDR, scopes and curves."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import FrameProbe

from blender_ae import catalog, engine, materials, tonality, tone_scope

p = FrameProbe("tonal", 128, 64, 2)
s = p.scene
r = p.image(0.04, 0.25, 0.49)
ref = p.render()


def check(actual, expected, tol=0.011):
    assert np.allclose(actual, expected, atol=tol), (actual, expected)


def channels(n, show=False):
    return {ch.label: ch for _, ch in materials.fx_controls(n, shown=show)}


for adjust in (False, True):
    if adjust:
        r = engine.create(s, "ADJUST")
    for code in ("E06.24", "E06.25", "E06.18"):
        n = p.fx = catalog.apply(s, r, code)
        t = n.node_tree
        assert all(l.is_valid for l in t.links) and not materials.edited(n)
        check(p.render()[32, 64], ref[32, 64])
        if code == "E06.18":
            tonality.set_points(t, 1, [(0, 0), (0.04, 0.57), (1, 1)])
            tonality.set_points(t, 4, [(0, 0), (1, 0.75)])
            check(p.render()[32, 64], (0.57, 0.25, 0.49, 0.75), 0.022)
            tonality.reset(t)
            check(p.render()[32, 64], ref[32, 64])
        else:
            props = channels(n)
            assert len(props) == 28 and not props["通道"].keyable
            assert set(tonality.CLIP) <= props.keys()
            if code == "E06.24":
                assert "红色输入白色" not in channels(n, True)
                p.params(通道=2)
                assert "红色输入白色" in channels(n, True) and "输入白色" not in channels(n, True)
            else:
                assert props["红色输入白色"].section == "红色"
                assert props["输出白色"].section == "RGB"
            check(
                p.render(灰度系数=2, 红色灰度系数=2, **{"Alpha 输出白色": 0.75})[32, 64],
                (0.04**0.25, 0.5, 0.7, 0.75),
            )
            p.params(灰度系数=1, 红色灰度系数=1, 输入黑色=0.15, 输入白色=0.35, 输出黑色=0.33, 输出白色=0.67)
            check(p.render()[32, 64], (0.143, 0.5, 0.908, 0.75))
            check(p.render(剪切以输出黑色=1)[32, 64], (0.33, 0.5, 0.908, 0.75))
            check(p.render(剪切以输出白色=1)[32, 64], (0.33, 0.5, 0.67, 0.75))
            check(p.render(输出黑色=1, 输出白色=0)[32, 64], (1, 0.5, 0, 0.75))
            p.params(输出黑色=0, 输出白色=1, 输入黑色=0, 输入白色=1)
            ch = props["红色输入白色"]
            for tm, value in ((0, 1), (20, 0.1)):
                ch.set(0, value)
                ch.insert(tm)
            check(p.render(10)[32, 64], (0.04 / 0.55, 0.25, 0.49, 0.75))
            check(p.render(20)[32, 64], (0.4, 0.25, 0.49, 0.75))
        materials.change(r.obj, n["bae_fx"], "delete")
if adjust:
    engine.delete(s, r)
r = p.image(p.x * np.where(p.x < 0.5, 0.5, 1), 0.5, 0.125, np.where(p.x < 0.5, 0.5, 1))
first = p.add("E06.24")
counts, domain = tone_scope.samples(r, first)
assert domain == "素材" and np.all(counts.sum(axis=1) == 128 * 64)
assert counts[3, 128] == 64 * 64 and counts[3, 255] == 64 * 64
assert np.count_nonzero(counts[0]) == 128
first.inputs["红色输出白色"].default_value = 0.5
second = p.add("E06.25")
c, d = tone_scope.samples(r, second)
assert d == "效果输入" and c[0, 128:].max() == 0
assert c[1].tolist() == counts[1].tolist()
first.inputs["红色输出白色"].default_value = 1
c, d = tone_scope.samples(r, second)
assert d == "效果输入" and np.array_equal(c, counts)
p.clear()
for code in ("P07.10", "P07.11", "P05.13"):
    n = catalog.apply(s, r, code)
    assert not materials.edited(n)
    assert np.isfinite(p.render()).all()
    p.clear()
p.finish("tonal")
