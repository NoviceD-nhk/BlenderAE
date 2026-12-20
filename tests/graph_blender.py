# SPDX-License-Identifier: GPL-3.0-or-later
"""Graph velocities, holds, separate axes and spatial speeds in Blender 5.3."""

import sys
from math import hypot
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_ae as ba
from blender_ae import animation, curve_edit, engine, graph, timeline

ba.register()
s = engine.new_scene(width=360, height=216, duration=180)
bpy.context.window.scene = s
row = engine.create(s, "SOLID", "测试")
ch = animation.channels(row)["P"]
control = animation.channels(row)["T"]
for t, x, y in ((12, 0, 0), (42, 3, 4), (132, -2, 4)):
    ch.set(0, x)
    ch.set(1, y)
    ch.insert(t)
    control.set(3, 5 + (132 - t) * 0.75)
    control.insert(t)
assert len(ch.fcurves()) == 3
tr = timeline.Track(0, 600, 0, 4)


def traces(label, channel):
    return graph.traces(s, {(row.name, label): channel}, tr)


p = traces("P", ch)
print("speed", p[0].points, flush=True)
assert len(p) == 1 and p[0].speed and p[0].unit == "m/秒"
assert abs(p[0].points[0][1] - 5) < 0.001
assert abs(p[0].points[-1][1] - 5 / 3) < 0.001
assert len(traces("T", control)) == 1 and abs(traces("T", control)[0].points[0][1] - 95) < 0.00001
curves = ch.fcurves()
for side, influence, val in ((1, 22, 2.4), (-1, 9, 0.8)):
    at = 12 if side > 0 else 42
    curve_edit.tangent_edit(curves, -1, at, side, influence, val, True, 30)
    for f in curves:
        f.update()
    actual = next(v for t, v, k in traces("P", ch)[0].points if t == at and k in (side, 0))
    assert abs(actual - val) < 0.001, (actual, val)
for fc in ch.fcurves():
    derivative = graph.derivative(fc)
    for i in range(13, 42):
        actual = derivative(i)
        expected = (fc.evaluate(i + 0.03) - fc.evaluate(i - 0.03)) / 0.06
        assert abs(actual - expected) < 0.0001, (i, actual, expected)
s.bae.graph_kind = "VALUE"
assert [g.axis for g in traces("P", ch)] == [0, 1, 2]
s.bae.graph_kind = "SPEED"
trace = traces("T", control)[0]
assert abs(trace.points[0][1] + 22.5) < 0.001
for fc in control.fcurves():
    fc.keyframe_points[0].interpolation = "CONSTANT"
    fc.update()
assert abs(traces("T", control)[0].points[0][1]) < 0.001
s.bae.graph_kind = "VALUE"
assert all(abs(v - 95) < 0.001 for t, v in traces("T", control)[0].runs[1])
ch.set(2, 1.2)
ch.insert(24, 2)
ch.fcurves(2)[0].keyframe_points[0].interpolation = "LINEAR"
ch.fcurves(2)[0].update()
s.bae.graph_kind = "AUTO"
p = traces("P", ch)
print("Z", p[0].points, flush=True)
assert abs(p[0].points[0][1] - hypot(2.4, 3)) < 0.001
assert {k for t, v, k in p[0].points if t == 24} == {-1, 1}
print("GRAPH PASS", flush=True)
ba.unregister()
