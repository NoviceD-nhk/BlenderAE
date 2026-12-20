# SPDX-License-Identifier: GPL-3.0-or-later
"""Integer ramps, HDR PSD channels, short and wide block lengths, ICC and EXR packing."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe
from icc_fixture import file, matrix_file
from psd_fixture import deep_psd, encode_plane

from blender_ae import engine, fill, icc, materials, psd

p = FrameProbe("psddepth", 96, 64, 2)
s = p.scene
x, y = p.x, p.y
rgba = np.stack([0.6 * x + 0.12, y, 0.25 * (1 - x) + 0.5, np.where(x > 0.6, 0.74125, 0.42325)], axis=-1)
mask = np.where(y > 0.6, 0.851, 1)
rgba[15, 27:29, 0] = np.array([30000, 30001]) / 65535
for depth in (8, 16, 32):
    for large in (False, True):
        for mode in (0, 1, 2, 3):
            raw = encode_plane(rgba[:, :, 0], depth, mode, large)
            result = psd.channel(raw, p.w, p.h, depth, large)
            assert np.max(abs(result - rgba[:, :, 0])) < (1 / (2**depth - 1) if depth < 32 else 1.0e-7)
            try:
                psd.channel(raw[:-5], p.w, p.h, depth, large)
                raise AssertionError("truncated channel accepted")
            except ValueError:
                pass


def test(depth, profile=None, gray=False, large=False, main=False):
    pic = rgba.copy()
    if depth == 32:
        pic[8:20, 32:46, 0] = 3.71515
        pic[8:20, 32:46, 2] = -0.1
    path = WORK / ("渐变" + str(depth) + (".psb" if large else ".psd"))
    deep_psd(path, pic, depth, mask=mask, profile=profile, gray=gray, large=large, main=main)
    if p.row:
        engine.delete(s, p.row)
    p.row = engine.load(s, str(path), 0)
    assert p.row.title == "亮部"
    im = materials.tree_for(p.row.obj).nodes["BA.Image"].image
    assert im.is_float and im.packed_file and im.alpha_mode == "PREMUL"
    actual = fill.source_data(im)[::-1]
    if depth < 32:
        top = 2**depth - 1
        expected = np.rint(pic * top) / top
        alpha = np.rint(mask * top) / top
    else:
        expected = pic
        alpha = mask
    rgb = expected[..., :3]
    if gray:
        rgb[:] = rgb[:, :, :1]
    if depth != 32:
        if profile:
            rgb[:] = rgb**2
        else:
            rgb[:] = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    if profile and not gray:
        # XYZ tags are signed 15.16 fixed-point values. Account for the
        # primary quantisation explicitly, especially above diffuse white.
        dest = icc.builtin("linear").matrix
        source = np.rint(dest * 65536) / 65536
        rgb[:] = rgb @ np.linalg.solve(dest, source).T
    expected[:, :, 3] *= alpha
    rgb *= expected[:, :, 3:4]
    err = abs(actual - expected).max()
    print("DEPTH", depth, large, gray, main, "icc", im["bae_psd_profile"], err, flush=True)
    assert err < 5.0e-7
    assert bool(im["bae_psd_profile"]) == bool(profile)
    if depth == 16 and not gray and not profile:
        pair = actual[15, 27:29, 0]
        assert 0.0000001 < pair[1] - pair[0] < 0.00002, pair
    screen = p.render()
    i, j = 24, 43
    # The render is stored as a straight-alpha PNG, the layer as premultiplied EXR.
    assert np.allclose(screen[i, j, :3], actual[-1 - i, j, :3] / actual[-1 - i, j, 3], atol=0.015)
    return im.name, actual[::-1].copy()


test(16, main=True)
test(16, large=True)
test(16, gray=True)
test(8, matrix_file(2))
from struct import pack

mono = file({b"kTRC": b"para" + bytes(8) + pack(">i", 2 * 65536)}).replace(b"RGB ", b"GRAY")
test(16, mono, gray=True)
test(32, matrix_file(2), large=True)
name, expected = test(32)
file = WORK / "位深.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(file))
bpy.ops.wm.open_mainfile(filepath=str(file))
im = bpy.data.images[name]
recovered = fill.source_data(im)
assert np.array_equal(recovered, expected)
assert recovered.max() > 1.4 and recovered.min() < 0
p.finish("depth")
