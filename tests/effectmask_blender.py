# SPDX-License-Identifier: GPL-3.0-or-later
"""Mask references are effect-local. Exercise the evaluated EEVEE pixels."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import numpy as np
from frame_probe import FrameProbe

from blender_ae import compositions, deform, engine, fx_mix, materials, model, paths

p = FrameProbe("effectmask", 128, 80, 5)
s = p.scene
row = p.image(0.8, 0.6, 0.25)
obj = row.obj
w, h = deform.bounds(obj)


def rect(x, y, u, v):
    return [((i - 0.5) * w, (j - 0.5) * h) for i, j in ((x, y), (u, y), (u, v), (x, v))]


mask = paths.append(row, rect(0.12, 0.12, 0.65, 0.88))
base = p.render()
assert base[40, 40, 3] > 0.98 and base[40, 105, 3] < 0.01
f = p.add("E04.06")
fx_mix.set_masks(obj, f, [0])
mid = p.render()
assert np.allclose(mid[40, 40], (0.2, 0.4, 0.75, 1), atol=0.02)
assert np.allclose(mid[40, 105], (0.8, 0.6, 0.25, 1), atol=0.02)
assert not materials.edited(f)
key, ch = fx_mix.channel(f)
ch.set(0, 0)
ch.insert(0)
ch.set(0, 100)
ch.insert(20)
assert np.allclose(p.render(10)[40, 40], (0.5, 0.5, 0.5, 1), atol=0.02)
assert np.allclose(p.render(0)[40, 40], (0.8, 0.6, 0.25, 1), atol=0.02)
mask = paths.append(row, rect(0.4, 0.2, 0.9, 0.75))
fx_mix.set_masks(obj, f, [0, 1])
paths.socket(mask, 1, "模式").default_value = 4
both = p.render(20)
assert np.allclose(both[40, [30, 65, 104], 0], [0.8, 0.2, 0.8], atol=0.02)
paths.socket(mask, 1, "模式").default_value = 3
minus = p.render(20)
assert np.allclose(minus[40, [30, 65, 104], 0], [0.2, 0.8, 0.8], atol=0.02)
paths.socket(mask, 1, "模式").default_value = 2
union = p.render(20)
assert np.allclose(union[40, [30, 65, 104], 0], [0.2, 0.2, 0.2], atol=0.02)
paths.socket(mask, 1, "不透明度").default_value = 50
assert abs(p.render(20)[40, 104, 0] - 0.5) < 0.02
paths.remove(row)
assert fx_mix.refs(f) == (0,)
assert np.max(abs(p.render(20) - mid)) < 0.02
f2 = p.add("E04.06")
fx_mix.set_masks(obj, f2, [0])
assert np.allclose(p.render(20)[40, [40, 105], 0], [0.8, 0.8], atol=0.02)
materials.change(obj, f2["bae_fx"], "delete")
assert np.max(abs(p.render(20) - mid)) < 0.02

gauss = p.add("E02.11", 模糊度=2)
for t, z in ((0, 0.8), (20, 0.2), (10, 0.5)):
    im = p.render(t)
    assert np.allclose(im[40, [40, 104], 0], (z, 0.8), atol=0.03)
fx_mix.set_masks(obj, f, [])
assert p.render(20)[40, 104, 3] < 0.02
fx_mix.set_masks(obj, f, [0])
assert p.render(20)[40, 104, 3] > 0.98
p.clear()
assert p.render(20)[40, 104, 3] < 0.02
row = p.image(1.0, 0.6, 0.2, p.disc)
obj = row.obj
shadow = p.add("E15.08", 距离=12, 方向=90, 柔和度=0)
ungated = p.render()
mask = paths.append(row, rect(0.5, 0.45, 1, 1))
fx_mix.set_masks(obj, shadow, [0])
res = p.render()
partial = p.render(效果不透明度=50)
assert np.allclose(ungated[[32, 46], 102, 3], (0.5, 0.5), atol=0.02)
assert np.allclose(res[[32, 46], 102, 3], (0, 0.5), atol=0.02)
assert np.allclose(partial[[32, 46], 102, 3], (0, 0.25), atol=0.02)
assert np.allclose(res[40, 64], (1, 0.6, 0.2, 1), atol=0.02)
paths.remove(row)
assert not fx_mix.refs(shadow)
assert np.allclose(p.render()[[32, 46], 102, 3], (0.25, 0.25), atol=0.02)
row = p.image()
obj = row.obj
mask = paths.append(row, rect(0.52, 0.2, 0.8, 0.8))
mir = p.add("E07.22")
fx_mix.set_masks(obj, mir, [0])
res = p.render()
assert np.allclose(res[40, [80, 115], 0], (1 - 80.5 / 128, 115.5 / 128), atol=0.02)
assert abs(res[10, 80, 0] - 80.5 / 128) < 0.02
duplicate = engine.duplicate(s, row)
dupfx = materials.effects(duplicate.obj)[0]
duplicate_mask = deform.mask_node(duplicate.obj)
assert materials.surface_tree(duplicate.obj).nodes[fx_mix.LAYER_MASK].node_tree == duplicate_mask.node_tree
assert duplicate_mask.node_tree != mask.node_tree
fx_mix.set_masks(duplicate.obj, dupfx, [])
assert not fx_mix.refs(dupfx) and fx_mix.refs(mir) == (0,)
engine.delete(s, duplicate)
row = p.row
p.add("E02.11", 模糊度=1)
res = p.render()
assert np.allclose(res[40, [80, 115], 0], (1 - 80.5 / 128, 115.5 / 128), atol=0.02)
model.select(s, row)
nest = compositions.nest(s, "测试")
res = p.render()
assert np.allclose(res[40, [80, 115], 0], (1 - 80.5 / 128, 115.5 / 128), atol=0.02)
p.finish("effectmask")
