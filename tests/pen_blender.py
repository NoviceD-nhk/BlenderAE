# SPDX-License-Identifier: GPL-3.0-or-later
"""Subdividing a path preserves ordinary masks, unrelated keys, and easing."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import path_edit as edit
from blender_ae import paths, point_tools

p = FrameProbe("pen", 160, 100, 2)
row = p.image()
s = p.scene
pts = [(-3, -1), (2.5, -1), (2, 1), (-2, 1)]
n = paths.append(
    row,
    pts,
    [(1, -0.6), (0.85, 0.6), (0, 0), (0, 0)],
    incoming_arms=(None, (-0.5, -0.9), None, None),
    ratios=(1.7,),
)
paths.append(row, [(-2, -1), (0, 0.8), (1, 1)], closed=False)
n[paths.ACTIVE] = 1


def controls():
    return dict(paths.channels(row.obj))


def key(tag, t, x, y):
    c = controls()[tag]
    c.set(0, x)
    c.set(1, y)
    c.insert(t)
    return c


def pose(t):
    s.frame_set(t)
    pts, tangents = point_tools.mask_geometry(n)
    return np.array(pts), np.array(tangents), np.array(point_tools.in_handles(n, tangents))


def point(geometry, j, t):
    a, out, inc = geometry
    k = (j + 1) % len(a)
    u = 1 - t
    return u**3 * a[j] + 3 * u * u * t * (a[j] + out[j]) + 3 * u * t * t * (a[k] + inc[k]) + t**3 * a[k]


key("mask:0", 0, -3, -1)
key("mask:0", 30, -2, -1.3)
key("mask:handle:0", 0, 1, -0.6)
key("mask:handle:0", 30, 0.7, -0.2)
key("mask:handle:in:1", 0, -0.5, -0.9)
key("mask:handle:in:1", 30, -1, -0.75)
key("mask:p1:1", 0, 0, 0.8)
other = key("mask:p1:1", 40, 1.5, 0.6)
ref_path = other.path
for c in controls().values():
    for t in c.times():
        c.ease(t, "BEZIER")
for tag in ("mask:1", "mask:handle:1"):
    controls()[tag].insert(8)
frames = (0, 4, 8, 11, 16, 23, 27, 30, 40)
old = {t: pose(t) for t in frames}
images = {t: p.render(t) for t in (0, 17, 30)}
s.frame_set(15)
t = 0.37
assert edit.insert(row, 0, t) == 1
assert paths.count(n, 0) == 5
assert controls()["mask:p1:1"].path == ref_path
assert controls()["mask:2"].times() == [8]
for f in frames:
    geom = pose(f)
    for u in np.linspace(0, 1, 41):
        pos = point(geom, 0, u / t) if u < t else point(geom, 1, (u - t) / (1 - t))
        assert np.allclose(pos, point(old[f], 0, u), atol=0.00025), (f, u, pos, point(old[f], 0, u))
        assert np.allclose(point(geom, 4, u), point(old[f], 3, u), atol=1e-4)
for f, original in images.items():
    delta = np.mean(abs(p.render(f) - original))
    print("SPLIT", f, delta, flush=True)
    assert delta < 0.00005
peak = len(n.inputs)
edit.remove(row, 1)
for f in frames:
    assert np.allclose(pose(f), old[f], atol=0.0001)
assert controls()["mask:p1:1"].times() == [0, 40]
assert controls()["mask:p1:1"].path == ref_path
assert paths.count(n, 0) == 4
assert edit.insert(row, 3, 0.63) == 4
assert len(n.inputs) == peak
for f in frames:
    assert np.allclose(pose(f)[0][4], point(old[f], 3, 0.63), atol=0.0001)
edit.remove(row, 4)
for f in frames:
    assert np.allclose(pose(f), old[f], atol=0.0001)
s.frame_set(12)
base = pose(12)
g = edit.Gesture(row, 12, "MOVE", 0, (0, 1))
g.move(row, (0.2, 1.3))
assert np.allclose(pose(12)[0], base[0] + (0.2, 0.3), atol=0.0001)
g.cancel(row)
for f in frames:
    assert np.allclose(pose(f), old[f], atol=0.0001)
s.frame_set(12)
g = edit.Gesture(row, 12, "BEND", 2, (0, 1), 0.5)
g.move(row, (0, 2))
bent = pose(12)
assert np.allclose(point(bent, 2, 0.5), (0, 2), atol=1e-4)
assert np.allclose(point(bent, 1, 0.5), point(base, 1, 0.5), atol=1e-4)
g.cancel(row)
assert not paths.socket(n, 0, "手柄 3")
for f in frames:
    assert np.allclose(pose(f), old[f], atol=0.0001)
s.frame_set(12)
g = edit.Gesture(row, 12, "BEND", 0, (0, 1), 0.3)
g.move(row, (0, 1.2))
bent = pose(12)
assert np.allclose(point(bent, 0, 0.3) - point(base, 0, 0.3), (0, 0.2), atol=0.0001)
assert np.allclose(point(bent, 3, 0.3), point(base, 3, 0.3), atol=0.0001)
g.cancel(row)
for f in frames:
    assert np.allclose(pose(f), old[f], atol=0.0001)
s.frame_set(12)
g = edit.Gesture(row, 12, "CONVERT", 2, (2, 1))
g.move(row)
assert controls()["mask:handle:2"].times() == [8, 12, 30]
assert np.linalg.norm(pose(12)[1][2]) > 0.1
assert np.linalg.norm(pose(8)[1][2]) < 1e-5
g.cancel(row)
assert not paths.socket(n, 0, "手柄 3")
for f in frames:
    assert np.allclose(pose(f), old[f], atol=0.0001)
n[paths.ACTIVE] = 2
try:
    edit.insert(row, 2, 0.5)
    raise AssertionError("open path treated as closed")
except ValueError:
    pass
edit.insert(row, 0, 0.25)
assert controls()["mask:p1:2"].path == ref_path
assert controls()["mask:p1:1"].times() == [0, 40]
assert np.allclose(controls()["mask:p1:1"].values(), [-1.125, -0.6], atol=1e-4)
edit.remove(row, 1)
assert controls()["mask:p1:1"].path == ref_path
edit.remove(row, 1)
assert "mask:p1:2" not in controls()
assert not controls()["mask:p1:1"].times()
try:
    edit.remove(row, 0)
    raise AssertionError("path reduced below two points")
except ValueError:
    pass
p.finish("pen")
