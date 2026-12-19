"""Compare live video, nested NLA playback and independent instances."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe

from blender_ae import animation, compositions, engine, materials
from blender_ae.dialogs import finish
from blender_ae.timing import Span

p = FrameProbe("flatmedia", 96, 64, 3)
s = p.scene
s.render.fps = 12
c = bpy.context
path = next(WORK.glob("testmovie*.mp4"), None)
assert path, "请先运行 media"
p.row = engine.load(s, str(path), 0)
uid = p.row.name


def center(t):
    return p.render(t)[32, 48, :3]


def require(actual, expected):
    assert np.allclose(actual, expected, atol=0.026), (actual, expected)


def fields():
    return {ch.label: ch for _, ch in materials.fx_controls(p.fx)}


base = np.asarray([center(i) for i in range(6)])

s.frame_set(0)
n = p.add("E02.11", 模糊度=4)
p.fx = None
p.row = compositions.nest(s, "视频预合成")
print("nested", p.row.kind, p.row.first, p.row.end, flush=True)
assert p.row.kind == "FLAT"
for t in range(6):
    require(center(t), base[t])
engine.change_span(s, p.row, Span.read(p.row).retime(200))
for t in range(12):
    require(center(t), base[t // 2])
p.add("E19.02")
fields()["残影时间"].set(0, -4 / 12)
fields()["残影运算符"].set(0, 7)
finish(c)
require(center(10), (base[1] + base[5]) / 2)
p.clear()
uid = p.uid
dup = engine.duplicate(s, p.row)
duid = dup.name
engine.change_span(s, dup, Span.read(dup).retime(100))
orig = s.bae.layers[uid]
orig.obj.scale[:2] = (0.5, 0.5)
orig.obj.location.x = -s.bae.width * 0.25
dup.obj.scale[:2] = (0.5, 0.5)
dup.obj.location.x = s.bae.width * 0.25
a = p.render(4)
require(a[32, 24, :3], base[2])
require(a[32, 72, :3], base[4])
engine.delete(s, s.bae.layers[duid])
p.row.obj.scale[:2] = (1, 1)
p.row.obj.location.x = 0
from blender_ae import deform

j = deform.add_pin(p.row, (0, 0), 0)
animation.channels(p.row)[j].insert(4)
require(center(10), base[5])
bpy.ops.wm.save_as_mainfile(filepath=str(WORK / "flatmedia.blend"))
bpy.ops.wm.open_mainfile(filepath=str(WORK / "flatmedia.blend"))
p.scene = c.scene
require(center(6), base[3])
p.finish("flatmedia")
