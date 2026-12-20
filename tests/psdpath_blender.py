# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable vector masks with cropped coordinates and coexisting raster alpha."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe
from psd_fixture import vector_psd

from blender_ae import animation, deform, engine, paths, point_tools, psd

p = FrameProbe("vectorpsd", 96, 64, 3)
s = p.scene
path = WORK / "矢量蒙版.psd"


def create(dual=True, flags=0):
    if p.row:
        engine.delete(s, p.row)
    vector_psd(path, dual=dual, flags=flags)
    p.row = engine.load(s, str(path), 0)
    return deform.mask_node(p.row.obj)


n = create()
assert paths.indices(n) == (0, 1)
assert paths.socket(n, 1, "模式").default_value == 3
pts, arms = point_tools.mask_geometry(n)
left = point_tools.in_handles(n, arms)
print("POINTS", pts, arms, left, flush=True)
unit = s.bae.width / 96
assert np.allclose(pts[0], np.array([-24, 16]) * unit)
assert np.allclose(arms[0], np.array([4, 10]) * unit)
assert np.allclose(left[0], np.array([-8, -8]) * unit)
assert np.allclose(left[1], -2 * np.array(arms[1]))


def check(expected, t=0):
    data = p.render(t)
    vals = data[32, [15, 30, 46, 60, 69, 78], 3]
    print("IMAGE", vals, flush=True)
    assert np.allclose(vals, expected, atol=0.01)
    return data


original = check([0, 1, 0, 1, 0, 0])
ch = animation.resolve(p.row, "mask:handle:in:0")
ch.insert(0)
ch.set(0, 1.3)
ch.insert(10)
changed = check([0, 1, 0, 1, 0, 0], 10)
print("arm", abs(original - changed).mean(), flush=True)
assert abs(original - changed).mean() > 0.005
assert psd.reload(s, p.row) == (1, 0) and ch.times() == [0, 10]
assert np.allclose(p.render(10), changed, atol=0.005)
n = create(False)
check([0, 1, 0, 1, 1, 0])
n = create(False, 1)
check([1, 0, 1, 0, 0, 1])
n = create(False, 4)
check([1, 1, 1, 1, 1, 1])
p.finish("psdpath")
