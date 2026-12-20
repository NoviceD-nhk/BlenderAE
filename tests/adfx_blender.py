# SPDX-License-Identifier: GPL-3.0-or-later
"""Render per-effect mask areas and opacity in the adjustment compositor."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import numpy as np
from frame_probe import FrameProbe

from blender_ae import (
    adjust_masks,
    adjustment,
    catalog,
    engine,
    fx_mix,
    materials,
    paths,
)

p = FrameProbe("adfx", 160, 100, 4)
p.image(0, 1, 0)
s = p.scene
r = engine.create(s, "ADJUST")
obj = r.obj


def rect(x):
    m = paths.append(r, [(x - 0.8, -1.5), (x + 0.8, -1.5), (x + 0.8, 1.5), (x - 0.8, 1.5)])
    return m


def get(red, t=20):
    engine.refresh(s)
    a = p.render(t)
    row = a[50, [16, 48, 80, 112, 144]]
    print("sample", t, row[:, 0].round(3), row[:, 3].round(3), flush=True)
    assert np.allclose(row[:, 0], red, atol=0.015), row
    assert np.allclose(row[:, 1], 1 - np.array(red), atol=0.015), row
    assert np.min(row[:, 3]) > 0.985
    return a


n = materials.add(obj, "INVERT")
m = rect(-2)
left = [0, 1, 0, 0, 0]
zero = [0] * 5
both = [0, 1, 0, 0.5, 0]
get(left)
fx_mix.set_masks(obj, n, [0])
assert not materials.edited(n)
get(left)
_, ch = fx_mix.channel(n)
ch.set(0, 0)
ch.insert(0)
ch.set(0, 100)
ch.insert(20)
get([0, 0.5, 0, 0, 0], 10)
m = rect(2)
fx_mix.set_masks(obj, n, [0, 1])
paths.socket(m, 1, "不透明度").default_value = 50
get(both)
other = materials.add(obj, "INVERT")
fx_mix.set_masks(obj, other, [0])
get([0, 0, 0, 0.5, 0])
materials.change(obj, n["bae_fx"], "delete")
# Right is now the overall layer gate and left only affects the remaining invert.
get(zero)
fx_mix.set_masks(obj, other, [])
get(both)
assert not adjustment.tree(obj).get(adjust_masks.TAG)
paths.socket(m, 1, "不透明度").default_value = 100
fx_mix.set_masks(obj, other, [1])
key = catalog.apply(s, r, "E11.08")
key.inputs["屏幕颜色"].default_value = (0, 1, 0, 1)
key.inputs["视图"].default_value = 11
fx_mix.set_masks(obj, key, [0])
key.inputs[fx_mix.AMOUNT].default_value = 50
engine.refresh(s)
a = p.render()
print("alpha", a[50, [16, 48, 80, 112, 144]].round(3), flush=True)
assert np.allclose(a[50, [16, 48, 80, 112, 144], 3], [1, 0.5, 1, 1, 1], atol=0.02)
assert np.allclose(a[50, 112], [1, 0, 1, 1], atol=0.02)
paths.remove(r)
assert fx_mix.refs(key) == (0,) and not fx_mix.refs(other)
materials.change(obj, other["bae_fx"], "delete")
assert np.allclose(p.render()[50, [16, 48, 80, 112, 144], 3], [1, 0.5, 1, 1, 1], atol=0.02)
paths.remove(r)
engine.refresh(s)
assert not fx_mix.refs(key) and not adjustment.tree(obj).get(adjust_masks.TAG)
assert np.allclose(p.render()[50, [16, 48, 80, 112, 144], 3], 0.5, atol=0.02)
p.finish("adfx")
