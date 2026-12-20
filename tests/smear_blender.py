# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the destination, protected surroundings, partial warp and rotated mask."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import deform, paths

p = FrameProbe("smear", 160, 100, 4)
p.image()
s = p.scene
w, h = p.row.obj["bae_size"]


def coord(x, y):
    return w * (x / 160 - 0.5), h * (y / 100 - 0.5)


def rect(a, b, x, y, *, closed=True):
    pts = [coord(a, b), coord(x, b), coord(x, y), coord(a, y)]
    n = deform.mask(p.row, pts, closed=closed)
    paths.socket(n, paths.selected(n), "模式").default_value = 1


rect(7, 5, 153, 95)
rect(24, 24, 58, 56)
base = p.render()
n = p.add("E07.29", 蒙版位移=(68 * w / 160, 20 * h / 100, 0))
for progress in (0, 50, 100):
    pixels = p.render(百分比=progress)
    x, y = int(41 + 68 * progress / 100), int(40 + 20 * progress / 100)
    print(
        "smear",
        progress,
        "empty",
        int((pixels[3:-3, 3:-3, 3] < 0.97).sum()),
        "center",
        pixels[y, x],
        "target",
        base[40, 41],
        flush=True,
    )
    print(
        "diff", np.abs(pixels[y - 8 : y + 8, x - 9 : x + 9, :2] - base[32:48, 32:50, :2]).max(), flush=True
    )
    assert pixels[3:-3, 3:-3, 3].min() > 0.97
    assert np.allclose(pixels[y - 8 : y + 8, x - 9 : x + 9, :2], base[32:48, 32:50, :2], atol=0.01)
    # The moved square must not reappear as a second sliver outside its target.
    yy, xx = np.ogrid[:100, :160]
    interior = (np.abs(pixels[..., 0] * 160 - 41) < 15) & (np.abs(pixels[..., 1] * 100 - 40) < 14)
    stray = interior & ((np.abs(xx - x) > 17) | (np.abs(yy - y) > 16))
    assert not np.any(stray), (progress, int(stray.sum()))
    for edge in (np.s_[:4, :], np.s_[-4:, :], np.s_[:, :6], np.s_[:, -6:]):
        assert np.allclose(pixels[edge], base[edge], atol=0.015)
a = p.render(百分比=100, 蒙版旋转=90, 蒙版缩放=140)
print("rotated", a[60, 109], a[60, 123], a[74, 109], a[3:-3, 3:-3, 3].min(), flush=True)
assert a[3:-3, 3:-3, 3].min() > 0.97
assert np.allclose(a[60, 109, :2], base[40, 41, :2], atol=0.015)
assert np.allclose(a[60, 123, :2], base[30, 41, :2], atol=0.015)
assert np.allclose(a[74, 109, :2], base[40, 51, :2], atol=0.015)
p.clear()
rect(86, 34, 130, 74)
p.add("E07.26", 百分比=100)
b = p.render()
print("reshaped", b[54, 108], b[54, 119], b[64, 108], b[3:-3, 3:-3, 3].min(), flush=True)
assert b[3:-3, 3:-3, 3].min() > 0.97
assert np.allclose(b[54, 108, :2], base[40, 41, :2], atol=0.015)
assert np.allclose(b[54, 119, :2], base[40, 49, :2], atol=0.015)
assert np.allclose(b[64, 108, :2], base[48, 41, :2], atol=0.015)
p.clear()
deform.remove(p.row, "ALL_MASKS")
rect(7, 5, 153, 95, closed=False)
rect(24, 24, 58, 56, closed=False)
p.add("E07.29", 蒙版位移=(68 * w / 160, 20 * h / 100, 0), 百分比=100)
c = p.render()
mask = deform.mask_node(p.row.obj)
assert all(not paths.is_closed(mask, j) for j in paths.indices(mask))
print("open traces", (abs(c - pixels)).mean(), c[60, 109])
assert np.allclose(c[60, 109, :2], base[40, 41, :2], atol=0.015)
assert np.allclose(c, pixels, atol=0.018)
p.finish("smear")
