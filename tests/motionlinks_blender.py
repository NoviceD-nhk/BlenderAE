# SPDX-License-Identifier: GPL-3.0-or-later
"""Motion dock operations work on stable layer IDs and leave other rows alone."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import numpy as np
from frame_probe import FrameProbe

from blender_ae import (
    animation,
    deform,
    engine,
    model,
)
from blender_ae import motion_curves as mc
from blender_ae import motion_links as mt
from blender_ae.timing import rate

p = FrameProbe("motionlinks")
s = p.scene
ls = s.bae.layers
b = engine.create(s, "SOLID").name
a = engine.create(s, "SOLID").name
ls[a].obj.location.x = -1
ls[b].obj.location.x = 1
model.select_ids(s, [a, b])
hub = mt.falloff(s)
s.frame_set(0)
print("FIELD", hub.obj.location[:], ls[a].obj.scale[:])
assert abs(ls[a].obj.scale.x - 1.5) < 0.001
assert all(f.driver.is_simple_expression for f in animation.channels(ls[a])["S"].drivers())
hub.obj.location.x = 1
s.frame_set(1)
assert abs(ls[b].obj.scale.x - 2) < 0.001 and abs(ls[a].obj.scale.x - 1) < 0.001
model.select(s, hub)
mc.trash(s)
s.frame_set(2)
assert abs(ls[b].obj.scale.x - 1) < 0.001
model.select_ids(s, [a, b])
mt.stare(s)
ls[b].obj.location.xy = (-1, 1)
s.frame_set(1)
print("TRACK", ls[a].obj.matrix_world.col[0][:])
assert ls[a].obj.matrix_world.col[0].y > 0.995
mc.trash(s)
ls[b].obj.location.xy = (1, 0)
s.frame_set(0)
model.select_ids(s, [a, b])
hub = mt.orbit(s)
s.frame_set(int(rate(s)))
print("ORBIT", ls[a].obj.matrix_world.translation[:])
assert np.allclose(ls[a].obj.matrix_world.translation[:2], (1, -2), atol=0.0001)
r = engine.create(s, "SOLID")
uid = r.name
s.frame_set(0)
tag = deform.add_pin(r, (0.23, 0.04), 0)
ch = animation.resolve(r, tag)
ch.set(1, 0.3)
ch.insert(18)
tag2 = deform.add_pin(r, (-0.32, 0.02), 0)
s.frame_set(0)
model.select(s, r)
ids = mt.pinplus(s)
assert len(ids) == 2
pin = ls[ids[0]]
s.frame_set(18)
ch = animation.resolve(ls[uid], tag)
print("PIN", ch.values(), [fc.driver.is_valid for fc in ch.drivers()])
assert np.allclose(ch.values(), (0.23, 0.3), atol=0.0001)
pin.obj.location.x = 0.38
animation.channels(pin)["P"].insert(24, 0)
s.frame_set(24)
print("PIN24", ch.values())
assert np.allclose(ch.values(), (0.38, 0.3), atol=0.0001)
engine.delete(s, ls[ids[0]])
s.frame_set(24)
assert not ch.drivers() and np.allclose(ch.values(), (0.23, 0.3), atol=0.0001)
p.finish("motionlinks")
