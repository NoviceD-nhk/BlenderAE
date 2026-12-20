# SPDX-License-Identifier: GPL-3.0-or-later
"""Native two-link rig and local wind, including reloading with autoexec disabled."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe

from blender_ae import deform, engine, layerfx, puppet, sway


def vertices(r):
    bpy.context.view_layer.update()
    return np.array(
        [v.co[:] for v in r.obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.vertices]
    )


p = FrameProbe("armdemo", 160, 100, 4)
s = p.scene
for typ in puppet.JOINTS:
    s.frame_set(0)
    r = engine.create(s, "SOLID", size=(4, 4))
    positions = [(-1, 0), (0, -1), (1, 0)]
    m = puppet.bind(s, r, typ, positions)
    c = puppet.connectors(m)
    last = c[puppet.JOINTS[typ][-1]]
    v = vertices(r)
    assert len(v) == 65**2 and all(l.is_valid for l in m.node_group.links)
    ids = [np.argmin(np.linalg.norm(v[:, :2] - np.array(pt), axis=-1)) for pt in positions]
    for frame, xy in [(24, (0.55, 0.8)), (44, (5, 2)), (65, (-1, 0))]:
        last.set(0, xy[0])
        last.set(1, xy[1])
        last.insert(frame)
    for i in [0, 12, 24, 44, 65]:
        s.frame_set(i)
        pts = vertices(r)[ids, :2]
        assert np.allclose(pts, np.array(puppet.pose(m)), atol=0.002), (typ, i, pts)
        assert np.isfinite(pts).all()
    s.frame_set(44)
    c["允许拉伸"].set(0, 1)
    assert np.allclose(vertices(r)[ids[-1], :2], (5, 2), atol=0.004)
    c["反向弯曲"].set(0, 1)
    s.frame_set(12)
    assert np.allclose(vertices(r)[ids, :2], np.array(puppet.pose(m)), atol=0.002)
    print("IK", typ, flush=True)

s.frame_set(0)
r = engine.create(s, "SOLID", size=(4, 4))
uid = r.name
m = sway.bind(s, r, [(0, 1), (0.15, 0), (0, -1)])
cs = puppet.connectors(m)
cs["循环时长"].set(0, 2)
v0 = vertices(r)
s.frame_set(23)
v = vertices(r)
assert (
    np.max(abs(v - v0)) > 0.2
    and np.max(abs(v[np.abs(v0[:, 0]) > 1.3] - v0[np.abs(v0[:, 0]) > 1.3])) < 1.0e-5
)
s.frame_set(60)
assert np.allclose(vertices(r), v0, atol=2e-5)
m2 = sway.bind(s, r, [(-1, 0), (-1, -1)])
m3 = sway.bind(s, r, [], "SWAY")
assert len(vertices(r)) == 129**2
assert all(l.is_valid for l in m3.node_group.links)
p0 = deform.add_pin(r, (-1, 1), 0)
p1 = deform.add_pin(r, (-1, 0), 0)
sway.from_pins(s, r, [p0, p1])
s.frame_set(32)
before = vertices(r)
assert before.shape == (129**2, 3)
file = WORK / "wind-check.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(file))
bpy.ops.wm.open_mainfile(filepath=str(file), use_scripts=False)
s = bpy.context.scene
r = s.bae.layers[uid]
assert len([m for m in r.obj.modifiers if layerfx.kind_of(m) == "STRAND"]) == 3
assert np.allclose(before, vertices(r), atol=2e-5)
p.finish("puppet")
