# SPDX-License-Identifier: GPL-3.0-or-later
"""Motion dock operations work on stable layer IDs and leave other rows alone."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import bpy
import numpy as np
from frame_probe import FrameProbe

from blender_ae import animation, engine, model
from blender_ae import motion_paths as mp

p = FrameProbe("motionpaths", 256, 144)
s = p.scene
ls = s.bae.layers


def vertices(r, f):
    s.frame_set(f)
    deps = bpy.context.evaluated_depsgraph_get()
    v = r.obj.evaluated_get(deps).data.vertices
    return np.array([vv.co[:] for vv in v])


r = mp.burst(s)
for f in (1, 5, 12, 24):
    v = vertices(r, f)
    print("burst", f, v.shape, np.max(v) if v.size else 0)
    if f < 18:
        assert len(v) == 48
    else:
        assert not len(v)
base = p.render(5)
print("pixels", np.sum(base[:, :, 3] > 0.1))
assert np.sum(base[:, :, 3] > 0.1) > 80
engine.delete(s, r)
ids = []
for i in range(3):
    a = engine.create(s, "NULL")
    a.obj.location.xy = (-1 + i * 1.25, i % 2)
    ids.append(a.name)
model.select_ids(s, ids)
r = mp.vector(s, "NETWORK")
v = vertices(r, 1)
print("vector", v.shape, v[:, 0].min(), v[:, 0].max())
assert v.shape == (12, 3)
ls[ids[-1]].obj.location.x = 3.0
assert vertices(r, 3)[:, 0].max() > 2.99
engine.delete(s, r)
a = ls[ids[-1]]
ch = animation.channels(a)["P"]
ch.insert(0)
ch.set(0, -3.0)
ch.insert(60)
s.frame_set(7)
model.select(s, a)
uid = mp.trace(s, tail=0.5)[0]
assert s.frame_current == 7
for f in (5, 30, 60, 80):
    v = vertices(ls[uid], f)
    print("trace", f, v.shape, (v[:, 0].min(), v[:, 0].max()) if v.size else 0)
    if f < 61:
        assert abs(v[:, 0].min() - (3 - f * 0.1)) < 0.03
    else:
        assert not v.size
p.finish("motionpaths")
