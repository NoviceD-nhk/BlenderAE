# SPDX-License-Identifier: GPL-3.0-or-later
"""Motion dock operations work on stable layer IDs and leave other rows alone."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import math

import numpy as np
from frame_probe import FrameProbe

from blender_ae import animation, engine, expressions, keys, model
from blender_ae import motion_curves as mc
from blender_ae.timing import rate

p = FrameProbe("motionvalues")
s = p.scene
ls = s.bae.layers
b = engine.create(s, "SOLID").name
a = engine.create(s, "SOLID").name
r = ls[a]
model.select(s, r)
ch = animation.channels(r)["P"]
for t, v in [(0, -1.0), (15, 1.0), (45, 1.6)]:
    ch.set(0, v)
    ch.insert(t)
keys.property_click(s, a, "P", False)
fc = ch.fcurves(0)[0]
base = np.array([fc.evaluate(k) for k in range(74)])
mc.decay(s, "excite")
print("弹性", fc.evaluate(17), fc.evaluate(15))
assert fc.evaluate(17) > base[17] + 0.1 and abs(fc.evaluate(15) - 1) < 0.001
mc.trash(s)
assert np.allclose([fc.evaluate(i) for i in range(74)], base)
mc.decay(s, "jump")
print("回弹", fc.evaluate(20), fc.evaluate(15))
assert fc.evaluate(20) < base[20] - 0.08 and abs(fc.evaluate(15) - 1) < 0.001
mc.trash(s)
mc.spin(s)
s.frame_set(int(rate(s)))
assert abs(r.obj.rotation_euler.z - math.pi / 2) < 0.001
mc.trash(s)
assert not animation.channels(r)["R"].times() and abs(r.obj.rotation_euler.z) < 0.0001
for hold in (False, True):
    mc.dynamics(s, strength=0.2, freq=3, seed=54, hold=hold)
    vals = [fc.evaluate(i) for i in range(12)]
    print("摇摆", hold, vals[0:4])
    assert not np.allclose(vals, base[:12])
    if hold:
        assert abs(vals[0] - vals[3]) < 0.0001
    mc.trash(s)
mc.smooth(s)
assert fc.keyframe_points[0].interpolation == "BEZIER"
assert abs(fc.evaluate(2) - base[2]) > 0.05
source = [fc.evaluate(i) for i in range(46)]
item = mc.animo(s)
slider = expressions.field(r.obj, item)
for i in (0, 15, 31, 45, 5):
    slider.set(0, 100 * i / 45)
    s.frame_set(0)
    print("进度", i, r.obj.location.x, source[i], ch.drivers()[0].driver.is_valid)
    assert abs(r.obj.location.x - source[i]) < 0.001
mc.trash(s)
assert not ch.drivers() and not expressions.stack(r.obj)
s.frame_set(0)
model.select_ids(s, [a, b])
mc.delay(s, frames=5, amount=50.0)
for i in (0, 15, 31, 45):
    s.frame_set(i + 5)
    print("延迟", i, ls[b].obj.location.x)
    assert abs(ls[b].obj.location.x - (source[i] + 1) / 2) < 0.001
mc.trash(s)
assert not animation.channels(ls[b])["P"].drivers()
s.frame_set(22)
assert abs(r.obj.location.x - source[22]) < 0.001
p.finish("motionvalues")
