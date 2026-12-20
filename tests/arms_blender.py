# SPDX-License-Identifier: GPL-3.0-or-later
"""An asymmetric split retains old pose, keyed tangents and the rendered silhouette."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import FrameProbe

from blender_ae import animation, paths, point_tools

p = FrameProbe("arms", 128, 80, 3)
a = p.image(0.86, 0.14, 0.54)
s = p.scene
n = paths.append(
    a, [(-2, -1), (2, -1), (2, 1), (-2, 1)], [(1, -0.7), (0.4, 0.3), (0, 0), (0, 0)], ratios=[1.6, 1, 1, 1]
)
old = "mask:handle:0"
new = "mask:handle:in:0"


def channel(tag):
    return animation.resolve(a, tag)


ch = channel(old)
ch.insert(0)
ch.set(0, 0.2)
ch.set(1, -1.3)
ch.insert(15)
for curve in ch.fcurves():
    curve.keyframe_points[0].interpolation = "BEZIER"
    curve.update()
before = [p.render(i) for i in (15, 0, 8)]
assert paths.split_arm(a, 0, 0)
assert channel(new).times() == [0, 15]
for j, frame in enumerate((15, 0, 8)):
    image = p.render(frame)
    print(frame, channel(old).values(), channel(new).values(), np.mean(abs(image - before[j])), flush=True)
    assert np.mean(abs(image - before[j])) < 0.0015
    assert np.allclose(channel(new).values(), np.asarray(channel(old).values()) * -1.6, atol=0.001)
pts, arms = point_tools.mask_geometry(n)
t = point_tools.in_handles(n, arms)
assert np.allclose(t[0], channel(new).values(), atol=0.001)
channel(new).set(0, 1.45)
channel(new).insert(8)
after = p.render(8)
assert np.mean(abs(before[-1] - after)) > 0.004
paths.undo_arm(a, 0, 0)
assert not channel(new) and channel(old).times() == [0, 15]
assert np.allclose(before[-1], p.render(8), atol=0.01)
p.finish("arms")
