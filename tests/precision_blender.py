# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare rendered matte boundaries to dense cubic samples."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import FrameProbe

from blender_ae import paths, point_tools

p = FrameProbe("precision", 960, 600, 32)
r = p.image()
s = p.scene


def reference():
    a, h = point_tools.mask_geometry(n)
    g = point_tools.in_handles(n, h)
    a, h, g = map(np.array, (a, h, g))
    b = np.roll(a, -1, axis=0)
    t = np.linspace(0, 1, 1057)[None, :, None]
    u = 1 - t
    xy = (
        a[:, None, :] * (u * u * u)
        + 3 * ((a + h)[:, None, :] * u + (b + np.roll(g, -1, axis=0))[:, None, :] * t) * t * u
        + b[:, None, :] * t * t * t
    )
    xy = (xy.reshape(-1, 2) / np.array(r.obj["bae_size"][:]) + 0.5) * (p.w, p.h)
    x, y = xy.T
    xp, yp = np.roll(x, -1), np.roll(y, -1)
    inside = np.zeros((p.h, p.w), bool)
    columns = np.arange(p.w) + 0.5
    for i in range(p.h):
        yc = i + 0.5
        ix = (y > yc) != (yp > yc)
        along = x[ix] + (xp[ix] - x[ix]) * (yc - y[ix]) / (yp[ix] - y[ix])
        for x0 in along:
            inside[i] ^= columns < x0
    return inside


def score(label):
    paths.socket(n, 0, "羽化").default_value = 0
    ideal = reference()
    actual = p.render()[..., 3]
    delta = abs(ideal.astype(float) - actual)
    mismatch = np.count_nonzero((actual > 0.5) != ideal)
    print(
        "QUALITY",
        label,
        "wrong",
        mismatch,
        "coverage",
        round(delta.sum(), 1),
        "bias",
        round(actual.sum() - ideal.sum(), 1),
        flush=True,
    )
    edge = np.logical_or.reduce(
        [(np.roll(ideal, (j, k), axis=(0, 1)) != ideal) for j in (-1, 0, 1) for k in (-1, 0, 1)]
    )
    leaks = np.count_nonzero((delta > 0.5) & ~edge)
    print("LEAK", leaks, flush=True)
    assert leaks < 8 and mismatch < 390, (label, leaks, mismatch)
    return mismatch


n = paths.append(
    r,
    [(-3, -1), (3, -1), (2.6, 1.8), (-2.6, 1.8)],
    [(0, -1.466), (0, 0), (-1.13, 0.69), (-0.83, -0.66)],
    incoming_arms=((0, 0), (0, -1.466), None, None),
)
score("bend")
paths.remove(r)
k = 0.552285
n = paths.append(
    r,
    [(4.8, 0), (0, 2.85), (-4.8, 0), (0, -2.85)],
    [(0, k * 2.85), (-4.8 * k, 0), (0, -2.85 * k), (4.8 * k, 0)],
)
score("ellipse")
paths.remove(r)
n = paths.append(
    r,
    [(-4, 0), (4, 0), (4, 2.95), (-4, 2.95)],
    [(1, -8), (0, 2), (0, 0), (0, 0)],
    incoming_arms=((0, -1), (-1, 7), None, None),
)
score("inflection")
p.finish("precision")
