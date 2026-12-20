# SPDX-License-Identifier: GPL-3.0-or-later
"""Pixel-percent cutoffs, transparency and pen masks, in the layer's own space."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import FrameProbe

from blender_ae import color_stats as stats
from blender_ae import (
    engine,
    fill,
    materials,
    matte_pixels,
    paintdata,
    paths,
    references,
)

p = FrameProbe("photometry", 128, 80, 2)
s = p.scene
grey = np.select([p.x < 0.25, p.x < 0.5, p.x < 0.75], [0.21, 0.33, 0.48], 0.61)
grey[21:23, 5:7] = 0
grey[46:48, 94:96] = 1
p.image(grey, grey, grey)


def measured():
    t = p.fx.node_tree
    im = paintdata.bank(t)
    assert t["bae_data_key"] != "spatial"
    return fill.source_data(im)


for code in ("E06.00", "E06.01", "E06.02"):
    n = p.add(code)
    corrected = p.render()
    print(code, measured()[0, 0:3, :3], flush=True)
    assert np.allclose(measured()[0, :2, 0], [0.21, 0.61], atol=0.0003)
    assert np.allclose(corrected[50, 16::32, 0], [0, 0.3, 0.675, 1], atol=0.02)
    restored = p.render(修剪黑色=0, 修剪白色=0)
    assert np.allclose(restored[50, 16::32, 0], [0.21, 0.33, 0.48, 0.61], atol=0.01)
    for control in ("修剪黑色", "修剪白色"):
        socket = n.inputs[control]
        socket.keyframe_insert("default_value", frame=0)
        socket.default_value = 0.1
        socket.keyframe_insert("default_value", frame=12)
    assert np.allclose(p.render(0), restored, atol=0.01)
    assert np.allclose(p.render(12), corrected, atol=0.01)
    p.clear()

# Alpha zero is ignored. The small dark patch is masked out, not averaged
# into the first visible bin. Inversion and changed shape re-analyze in place.
alpha = np.where(p.x < 0.75, 1, 0)
p.image(grey * alpha, grey * alpha, grey * alpha, alpha=alpha)
n = p.add("E06.02")
p.render()
assert np.allclose(measured()[0, :2, 0], [0.21, 0.48], atol=0.001)
w, h = p.row.obj["bae_size"][:]
mask = paths.append(p.row, [(-w / 4, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 4, h / 2)])
p.render()
print("MASK", measured()[0, :2, 0], flush=True)
assert np.allclose(measured()[0, :2, 0], [0.33, 0.48], atol=0.001)
mask.inputs["反转"].default_value = 1
p.render()
# Four dark pixels exceed the cutoff in this smaller 2560-pixel region.
print("INVERT", measured()[0, :2, 0], flush=True)
assert np.allclose(measured()[0, :2, 0], [0, 0.21], atol=0.001)
mask.inputs["反转"].default_value = 0
for i in (1, 4):
    port = mask.inputs[f"蒙版点 {i}"]
    port.keyframe_insert("default_value", frame=0)
    port.default_value[0] = 0
    port.keyframe_insert("default_value", frame=8)
p.render(8)
assert np.allclose(measured()[0, :2, 0], [0.48, 1], atol=0.001)
p.render(0)
assert np.allclose(measured()[0, :2, 0], [0.33, 0.48], atol=0.001)
p.clear()

# Compare the rasterised feathered subtraction to the actual render alpha.
mask = paths.append(
    p.row,
    [(-1.2, -1), (1.2, -1), (1.2, 1), (-1.2, 1)],
    [(0.2, -0.6), (0.6, 0.4), (-0.5, 0.44), (-0.4, -0.6)],
)
for name, value in (("模式", 3), ("羽化", 0.33), ("扩张", 0.1), ("不透明度", 76)):
    paths.socket(mask, 1, name).default_value = value
a = p.render()
params = matte_pixels.capture(p.row.obj, stats.reader(mask.id_data, 0))
matte = matte_pixels.alpha(params, p.w, p.h, 0, p.h)
err = abs(matte * alpha - a[..., 3]).mean()
print("MATTE", err, flush=True)
assert err < 0.01

# Changes to an earlier effect are reflected without moving the source.
p.image(grey, grey, grey)
inv = p.add("E04.06")
assert inv["kind"] == "CHANNEL_INVERT"
n = p.add("E06.02")
p.render()
assert np.allclose(measured()[0, :2, 0], [0.39, 0.79], atol=0.001)
inv.inputs["与原始图像混合"].default_value = 100
p.render()
assert np.allclose(measured()[0, :2, 0], [0.21, 0.61], atol=0.001)
p.clear()

n = p.add("E06.15")
for mode, expected in ((1, grey.mean()), (2, np.median(grey)), (3, 1), (4, 0), (5, 1), (6, 0)):
    a = p.render(示例=mode)
    print("LINK", mode, expected, a[37, 17, :3], flush=True)
    assert np.allclose(a[37, 17, :3], expected, atol=0.004)
for mode, expected in ((3, 0.61), (4, 0.21), (5, 0.61), (6, 0.21)):
    a = p.render(示例=mode, 剪切=0.1)
    assert np.allclose(a[37, 17, :3], expected, atol=0.004)
p.clear()

a0 = np.where(p.x < 0.3, 0.2, 0.8)
row = p.image(a0 * 0.28, a0 * 0.4, a0 * 0.36, alpha=a0)
n = p.add("E06.15")
for mode, expected in ((7, a0.mean()), (8, 0.8), (9, 0.8), (10, 0.2)):
    a = p.render(**{"示例": mode, "模板原始 Alpha": False})
    print("ALPHA", mode, expected, a[32, 27, 3], flush=True)
    assert np.allclose(a[32, 27, 3], expected, atol=0.01)
p.clear()

stops = np.select([p.x < 0.1, p.x < 0.4, p.x < 0.8], [0.16, 0.21, 0.48], 0.51)
p.image(stops, stops, stops)
n = p.add("E06.19")
for mode in (1, 2, 3):
    a = p.render(色调均化=mode)
    vals = a[33, [6, 37, 74, 117], 0]
    print("EQUAL", mode, vals, flush=True)
    assert vals[0] < 0.02 and vals[-1] > 0.98 and np.all(np.diff(vals) > 0.1)
p.image(0.28, 0.15, 0.1)
a = p.add("E06.20")
print(list(a.inputs.keys()), flush=True)
a.inputs["曝光度"].default_value = 1
n = p.add("E06.15")


def view(expect):
    result = p.render()[40, 68, :3]
    print(result, expect, n.node_tree.get("bae_data_key"), materials.edited(n), flush=True)
    assert np.allclose(result, expect, atol=0.01)
    assert not materials.edited(n)
    assert stats.compute(s, p.row, n) is not None


view((0.56, 0.30, 0.2))
a.inputs["曝光度"].default_value = 0
view((0.28, 0.15, 0.1))
a.inputs["曝光度"].default_value = 1
src = engine.create(s, "SOLID", color=(0.75, 0.25, 0.51, 1))
src.obj.location.x = 30
for _ in range(2):
    references.choose(s, p.row.obj, n, 0, src.name)
    view((0.75, 0.25, 0.51))
    references.choose(s, p.row.obj, n, 0)
    view((0.56, 0.30, 0.2))
p.finish("photometry")
