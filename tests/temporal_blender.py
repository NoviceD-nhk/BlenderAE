"""Check actual multi-frame sampling, independent copies and a moving precomposition."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe

from blender_ae import animation, catalog, compositions, engine, fx_clip, materials
from blender_ae.dialogs import finish
from blender_ae.timing import Span

p = FrameProbe("temporal", 96, 64, 3)
s = p.scene
s.render.fps = 12
c = bpy.context
path = next(WORK.glob("testmovie*.mp4"), None)
if not path:
    # Produce the same clip as the media test when run in isolation.
    src = engine.new_scene(width=96, height=64, fps=12, duration=6)
    c.window.scene = src
    src.eevee.taa_render_samples = 2
    r = engine.create(src, "SOLID", color=(1, 0, 0, 1))
    for f, value in ((0, (1, 0, 0, 1)), (5, (0, 0, 1, 1))):
        r.obj.color = value
        r.obj.keyframe_insert("color", frame=f)
    src.render.image_settings.media_type = "VIDEO"
    src.render.image_settings.file_format = "FFMPEG"
    src.render.ffmpeg.format = "MPEG4"
    src.render.ffmpeg.codec = "H264"
    src.render.filepath = str(WORK / "testmovie")
    bpy.ops.render.render(animation=True)
    path = next(WORK.glob("testmovie*.mp4"))
    c.window.scene = s
p.row = engine.load(s, str(path), 0)
uid = p.row.name


def center(t):
    return p.render(t)[32, 48, :3]


def require(actual, expected):
    assert np.allclose(actual, expected, atol=0.026), (actual, expected)


def fields():
    return {ch.label: ch for _, ch in materials.fx_controls(p.fx)}


base = np.asarray([center(i) for i in range(6)])
for code in catalog.FILTERS["timefx"]:
    s.frame_set(0)
    n = p.add(code)
    f = fields()
    if code == "E19.02":
        f["残影时间"].set(0, -5 / 12)
        f["残影运算符"].set(0, 7)
        require(center(5), (base[0] + base[5]) / 2)
        f["残影时间"].set(0, 3 / 12)
        require(center(1), (base[1] + base[4]) / 2)
        for i in range(1, 8):
            f["残影运算符"].set(0, i)
            assert np.isfinite(center(2)).all()
    elif code == "E19.05":
        f["时间偏移量"].set(0, -5 / 12)
        require(center(5), abs(base[0] - base[5]))
        f["时间偏移量"].set(0, 0)
        require(center(5), np.zeros(3))
    elif code == "E19.00":
        f["快门角度"].set(0, 0)
        require(center(4), base[4])
        f["快门角度"].set(0, 720)
        assert center(5)[0] > 0.025
    elif code == "E19.01":
        require(center(3), np.mean(base[1:6], axis=0))
    elif code == "E19.04":
        f["帧速率"].set(0, 3)
        require(center(3), base[0])
        require(center(5), base[4])
    elif code == "E19.06":
        f["最大移位时间"].set(0, 0)
        require(center(5), base[5])
        f["最大移位时间"].set(0, 1)
        require(center(5), base[0])
    elif code == "E19.07":
        require(center(5), (3 * base[2] + base[3]) / 4)
        require(center(4), (base[1] + 3 * base[2]) / 4)
        f["调整时间方式"].set(0, 2)
        f["源帧"].set(0, 1)
        require(center(5), base[1])
        f["源帧"].set(0, 4.5)
        require(center(1), (base[4] + base[5]) / 2)
    elif code == "E06.16":
        assert center(5)[1] > 0.075
        f["参考帧"].set(0, 5)
        require(center(5), base[5])
    else:
        assert p.render(3)[..., 3].mean() > 0.95
    p.clear()
    assert not [k for k in p.row.obj.active_material.keys() if k.startswith("bae_time_")]

s.frame_set(0)
p.add("E19.02")
f = fields()
f["残影运算符"].set(0, 7)
delay = f["残影时间"]
for frame, value in ((0, 0), (5, -5 / 12)):
    delay.set(0, value)
    delay.insert(frame)
assert delay.times() == [0, 5]
require(center(3), (base[3] + base[0]) / 2)
engine.change_span(s, p.row, Span.read(p.row).retime(200))
assert fields()["残影时间"].times() == [0, 10]
require(center(10), (base[5] + base[0]) / 2)
# Clipboard copies the animated control and creates fresh local time drivers.
fx_clip.copy(s, p.row, [p.fx])
src = p.fx
# With two existing instances AE pastes a new one, retaining both originals.
second = p.add("E19.02")
second.mute = True
s.frame_set(2)
fx_clip.insert(s, [p.row], fx_clip.clipboard)
fx_clip.clear()
p.fx = materials.effects(p.row.obj)[-1]
moved = fields()["残影时间"]
assert moved.times() == [2, 12] and moved.attr != delay.attr
assert not moved.drivers() and len(moved.fcurves()) == 1
fx_clip.reset(p.fx)
assert not moved.times() and abs(moved.values()[0] + 1 / 12) < 0.00001
materials.change(p.row.obj, p.fx["bae_fx"], "delete")
materials.change(p.row.obj, second["bae_fx"], "delete")
p.fx = src
assert fields()["残影时间"].times() == [0, 10]
require(center(10), (base[5] + base[0]) / 2)
clone = engine.duplicate(s, p.row)
p.row = clone
p.fx = materials.effects(clone.obj)[-1]
ch = fields()["残影时间"]
ch.disable()
ch.set(0, 0)
clone.solo = True
engine.refresh(s)
require(center(10), base[5])
engine.delete(s, clone)
engine.refresh(s)
p.row = s.bae.layers[uid]
require(center(10), (base[0] + base[5]) / 2)
engine.remap(s, p.row)
ch = animation.channels(p.row)["M"]
ch.set(0, 1 / 12)
ch.insert(10)
require(center(10), (base[0] + base[1]) / 2)
filename = str(WORK / "temporal.blend")
bpy.ops.wm.save_as_mainfile(filepath=filename)
bpy.ops.wm.open_mainfile(filepath=filename)
s = p.scene = c.scene
require(center(10), (base[0] + base[1]) / 2)
p.clear()
engine.delete(s, p.row)
r = engine.create(s, "SOLID", "移动色块", size=(1, 1), duration=20, color=(0.9, 0.35, 0.3, 1))
ch = animation.channels(r)["P"]
for f, x in [(0, -3), (6, 3)]:
    ch.set(0, x)
    ch.insert(f)
s.frame_set(0)
p.row = compositions.nest(s, "运动")
assert p.row.kind == "FLAT"
p.add("E19.02")
fields()["残影时间"].set(0, -0.5)
fields()["残影运算符"].set(0, 6)
finish(c)
assert np.all(p.render(6)[32, [18, 76], 3] > 0.95)
engine.change_span(s, p.row, Span.read(p.row).retime(200))
assert np.all(p.render(12)[32, [18, 76], 3] > 0.95)
p.clear()
s.frame_set(0)
p.add("E19.04")
fields()["帧速率"].set(0, 2)
finish(c)
assert p.render(10)[32, 18, 3] > 0.95 and p.render(12)[32, 76, 3] > 0.95
p.finish("temporal")
