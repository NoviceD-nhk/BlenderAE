"""Marker gestures, layer-time retiming, overlap fades and flash envelopes."""

import sys
from pathlib import Path
from types import SimpleNamespace

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import commands, compositions, engine, input, markers, model
from blender_ae.timing import Span

p = FrameProbe("markers", 128, 80, 4)
s = p.scene
s.render.fps = 20
c = bpy.context
p.image(0.3, 0.2, 0.1, p.disc)
o = p.row.obj
evt = SimpleNamespace(type="NUMPAD_ASTERIX", alt=False, ctrl=False, shift=False, oskey=False)
assert input.keyboard(c, evt) == ("new_mark",)
evt.alt = True
assert input.keyboard(c, evt) == ("edit_mark",)
assert markers.write(s, "", 22, "过场", 6, 4)
model.select(s, p.row)
s.frame_set(10)
assert commands._run(c, ("new_mark",)) == commands.OK
one = markers.marks(p.row)[0]["id"]
two = markers.write(s, p.uid, 30, "鼓点", 8, 2)
assert markers.lookup(s, p.uid, two)["comment"] == "鼓点"


def at(f):
    return p.render(f)[40, 64]


n = p.add("P04.09", 闪烁宽度=500)
measure = [at(f)[3] for f in [0, 5, 8, 10, 12, 15, 20, 30, 35]]
print("flash", measure, flush=True)
assert np.allclose(measure, [1, 1, 0.16, 0, 0.16, 1, 1, 0, 1], atol=0.27)
assert np.allclose(at(12), at(8), atol=0.27)
assert abs(n.inputs[markers.CUE].default_value - 0.1) < 1e-4
engine.change_span(s, p.row, Span.read(p.row).shift(2).retime(200))
assert markers.lookup(s, p.uid, two)["time"] == 62
assert markers.lookup(s, p.uid, two)["duration"] == 16
assert markers.marks(scene=s)[0]["time"] == 22
assert at(22)[3] < 0.02 and at(62)[3] < 0.02
clone = engine.duplicate(s, p.row)
ck = clone.name
markers.remove(s, ck, two)
assert len(markers.marks(clone)) == 1 and len(markers.marks(p.row)) == 2
engine.delete(s, clone)
engine.change_span(s, p.row, Span.read(p.row).retime(100).shift(-2))
markers.remove(s, p.uid, one)
assert at(10)[3] > 0.98 and at(30)[3] < 0.02
markers.write(s, p.uid, 15, "移动", 0, 3, two)
assert at(15)[3] < 0.02 and at(30)[3] > 0.98
markers.remove(s, p.uid, two)
assert at(15)[3] > 0.98
markers.write(s, p.uid, 20)
p.clear()
n = p.add("P04.12", 目标缩放=180)
a = p.render(0)
b = p.render(20)
print("scale", a[..., 3].sum(), b[..., 3].sum(), flush=True)
assert b[..., 3].sum() > a[..., 3].sum() * 2
p.clear()
p.add("P06.05")
assert at(20)[0] - at(15)[0] > 0.32
p.clear()
n = p.add("P04.20", 摆动幅度=55)
a = p.render(0)
b = max([p.render(i) for i in (20, 40, 60, 80)], key=lambda other: np.abs(a - other).mean())
print("shear", np.abs(a - b).mean(), flush=True)
assert np.abs(a - b).mean() > 0.008
p.clear()
engine.delete(s, p.row)
bottom = engine.create(s, "SOLID", "下面", color=(0, 0, 1, 1), first=0, duration=20)
uid = bottom.name
p.row = engine.create(s, "SOLID", "上面", color=(1, 0, 0, 1), first=10, duration=30)
n = p.add("P04.04")
red = [at(t)[0] for t in (10, 15, 20)]
print("fade", red, flush=True)
assert np.allclose(red, [0, 0.5, 1], atol=0.26)
other = s.bae.layers[uid]
engine.change_span(s, other, Span.read(other).trim("out", 30))
assert abs(at(20)[0] - 0.5) < 0.26
p.clear()
engine.change_span(s, other, Span.read(other).shift(24))
n = p.add("P04.07")
assert at(23)[0] > 0.97 and abs(at(32)[0] - 0.5) < 0.26
p.clear()
s.frame_set(15)
markers.write(s, p.uid, 25)
n = p.add("P04.09")
model.select(s, p.row)
p.row = compositions.nest(s, "标记时间")
p.fx = None
assert p.row.kind == "FLAT"
print("nested", at(25), at(18), flush=True)
assert at(25)[0] < 0.04 and at(18)[0] > 0.9
p.finish("markers")
