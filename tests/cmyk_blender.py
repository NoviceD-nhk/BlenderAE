# SPDX-License-Identifier: GPL-3.0-or-later
"""Press profiles, inverted ink planes, independent alpha and mask at import and reload."""

import sys
from itertools import product
from pathlib import Path
from struct import pack

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe
from icc_fixture import file
from psd_fixture import deep_psd

from blender_ae import animation, canvas, engine, icc, materials, paths, psd


def press(v4):
    # A synthetic reference transform, affine in all four input inks.
    # Independent of the interpolator and of the workstation's ICC files.
    points = np.array(list(product((0.0, 1.0), repeat=4)))
    rgb = 1 - (points[:, :3] + points[:, 3:]) / 2
    table = np.rint(rgb @ icc.builtin("linear").matrix.T * 32768).astype(">u2").tobytes()
    if v4:
        identity = b"curv" + bytes(8)
        clut = bytes((2, 2, 2, 2)) + bytes(12) + bytes((2, 0, 0, 0)) + table
        header = pack(">4s4xBB2x5I", b"mAB ", 4, 3, 32, 0, 0, 68, 68 + len(clut))
        tag = header + 3 * identity + clut + 4 * identity
    else:
        m = pack(">9i", *(np.eye(3).ravel().astype(int) * 65536))
        identity = pack(">HH", 0, 65535)
        tag = (
            b"mft2"
            + bytes(4)
            + bytes((4, 3, 2, 0))
            + m
            + pack(">HH", 2, 2)
            + identity * 4
            + table
            + identity * 3
        )
    return file({b"A2B0": tag}).replace(b"mntrRGB ", b"prtrCMYK")


p = FrameProbe("cmyk", 96, 64, 3)
s = p.scene
w, h = p.w, p.h
y, x = np.mgrid[:h, :w]
colors = np.zeros((h, w, 5))
colors[:, :, :4] = (1, 0.75, 0.5, 0.4)
colors[x < 48, 3] = 0.9
colors[12:19, 10:47, 3] = 0
colors[26:32, 30:38, :3] = (0.2, 0.6, 0.1)
colors[:, :, 4] = 0.75
mask = np.where(y < 32, 0.4, 1.0)
for depth, large, profile in [
    (8, False, None),
    (16, True, b"bad"),
    (8, True, press(False)),
    (16, False, press(True)),
]:
    if p.row:
        engine.delete(s, p.row)
        p.row = None
    path = WORK / ("分层印稿.psb" if large else "分层印稿.psd")
    deep_psd(path, colors, depth, cmyk=True, mask=mask, profile=profile, large=large)
    p.row = engine.load(s, str(path), 0)
    pic = materials.tree_for(p.row.obj).nodes["BA.Image"].image
    raw = np.array(pic.pixels[:]).reshape(h, w, 4)[::-1]
    assert pic["bae_cmyk"] and not pic["bae_gray"]
    assert np.allclose(raw[..., 3], colors[..., 4] * mask, atol=0.002)
    if profile and len(profile) > 100:
        expected = (colors[:, :, :3] + colors[:, :, 3:4]) / 2
        assert pic["bae_psd_profile"]
    else:
        expected = colors[:, :, :3] * colors[:, :, 3:4]
        expected = np.where(expected < 0.04045, expected / 12.92, ((expected + 0.055) / 1.055) ** 2.4)
        assert "CMYK" in canvas.status["text"] and not pic["bae_psd_profile"]
    err = abs(raw[:, :, :3] - expected * raw[:, :, 3:4]).max()
    print("CMYK", depth, large, bool(profile), err, flush=True)
    assert err < (0.004 if depth == 8 else 0.0001), err
    actual = p.render()
    assert np.allclose(actual[20, 20, :3], expected[-21, 20], atol=0.018)
    assert np.allclose(actual[h - 15, 20, 3], 0.3, atol=0.015)
    if not large and depth == 16:
        break
    path.unlink()

n = paths.append(p.row, [(-4, -2), (4, -2), (4, 2), (-4, 2)])
ch = animation.resolve(p.row, "mask:1")
ch.insert(0)
ch.set(1, -2.5)
ch.insert(20)
colors[:, :, 3] = 0.24
deep_psd(path, colors, 16, cmyk=True, mask=mask, profile=press(False))
assert psd.reload(s, p.row) == (1, 0)
assert animation.resolve(p.row, "mask:1").times() == [0, 20]
before = p.render(12)
path.unlink()
assert np.allclose(before[20, 20, :3], (0.62, 0.495, 0.37), atol=0.018)
blend = WORK / "press.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend))
bpy.ops.wm.open_mainfile(filepath=str(blend))
p.scene = bpy.context.scene
assert animation.resolve(p.row, "mask:1").times() == [0, 20]
assert np.allclose(before, p.render(12), atol=0.02)
p.finish("cmyk")
