"""Controllers work in a file with script auto-execution disabled."""

import json
import os
import sys
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import animation, catalog, engine, materials
from blender_ae import expressions as ex

WORK = Path(os.environ.get("BAE_TEST_DIR", str(ROOT / ".work")))
ba.register()
s = engine.new_scene(width=180, height=96, duration=120)
bpy.context.window.scene = s
a, b, c = [engine.create(s, "SOLID", title).name for title in ("甲", "乙", "丙")]
main = engine.create(s, "NULL", "控制台").name


def row(uid):
    return s.bae.layers[uid]


def ctrl(i):
    return animation.resolve(row(main), "ctrl:" + keys[i])


def link(dest, tag, index, i):
    ex.bind(s, row(dest), json.dumps([tag, index, main, keys[i]]))


def check(uid, tag, values):
    data = animation.resolve(row(uid), tag).values()
    assert np.allclose(data, values, atol=1e-4), (uid, tag, data, values)


keys = [catalog.apply(s, row(main), f"E08.{i:02}")["id"] for i in range(8)]
assert len(list(ex.panels(row(main).obj))) == 8
for index, value in enumerate([0.25, 0.36, 1.4]):
    ctrl(0).set(index, value)
link(a, "P", None, 0)
ctrl(1).set(0, 90)
link(a, "R", 2, 1)
ctrl(2).set(0, False)
link(b, "T", 3, 2)
fx = catalog.apply(s, row(a), "E09.15")
color = next(tag for tag, ch in materials.fx_controls(fx) if ch.is_color)
link(a, color, None, 3)
for index, value in enumerate([0.8, 0.1, 0.24, 1.0]):
    ctrl(3).set(index, value)
ex.configure(row(main).obj, keys[4], "镜号", ["一", "二", "三", "四"])
for t, v in [(0, 1), (8, 4)]:
    ch = ctrl(4)
    ch.set(0, v)
    ch.insert(t)
link(b, "P", 1, 4)
layer = ctrl(5)
layer.set(0, layer.choices.index("甲") + 1)
link(c, "P", None, 5)
try:
    layer.set(0, layer.choices.index("丙") + 1)
    raise AssertionError("Unexpected cycle")
except ValueError:
    pass
ctrl(6).set(0, -3)
ctrl(6).set(1, 4)
link(b, "P", 0, 6)
for t, v in [(0, 20), (10, 80)]:
    ch = ctrl(7)
    ch.set(0, v)
    ch.insert(t)
link(a, "T", 3, 7)
link(b, "R", 1, 7)
s.frame_set(5)
check(a, "P", [0.25, 0.36, 1.4])
check(a, "R", [0, 0, 90])
check(a, "T", [50])
check(b, "T", [0])
check(a, color, [0.8, 0.1, 0.24, 1])
check(b, "P", [-3, 1, 0])
check(b, "R", [0, 50, 0])
check(c, "P", [0.25, 0.36, 1.4])
ctrl(2).set(0, True)
layer.set(0, layer.choices.index("乙") + 1)
s.frame_set(9)
check(b, "T", [100])
check(c, "P", [-3, 4, 0])
print("POINTS, ROTATION, BOOLEAN, COLOR, MENU, LAYER AND SLIDER PASS", flush=True)
for code in ["P04.24", "P04.25"]:
    item = catalog.apply(s, row(main), code)
    ch = ex.field(row(main).obj, item)
    samples = []
    for t in (0, 7, 17, 27, 45, 73):
        s.frame_set(t)
        samples.append(ch.values()[0])
    assert len(set(samples)) >= 3 and max(samples) <= 100 and min(samples) >= 0, samples
    d = ch.drivers()[0].driver
    assert d.is_valid and d.is_simple_expression
    if code == "P04.24":
        assert all(float(i).is_integer() for i in samples)
        assert samples[0] == samples[3]
s.frame_set(5)
extra = engine.create(s, "SOLID", "本层").name
obj = row(extra).obj
for t, v in [(0, 0.25), (10, 1.5)]:
    obj.scale[1] = v
    obj.keyframe_insert(data_path="scale", index=1, frame=t)
s.frame_set(5)
old_y = obj.scale[1]
scale = catalog.apply(s, row(extra), "P04.26")
position = catalog.apply(s, row(extra), "P08.54")
ex.field(obj, scale[0]).set(0, 170)
ex.field(obj, position[2]).set(0, 1.5)
s.frame_set(5)
assert abs(obj.scale[1] - old_y) < 0.0001
check(extra, "S", [170, 100 * old_y, 100])
check(extra, "P", [0, 0, 1.5])
fx = catalog.apply(s, row(extra), "E09.15")
color2 = next(tag for tag, ch in materials.fx_controls(fx) if ch.is_color)
ex.bind(s, row(extra), json.dumps([color2, None, "new", "E08.03"]))
dup = engine.duplicate(s, row(extra)).name
copy = row(dup).obj
ex.field(copy, scale[0]).set(0, 70)
ex.field(copy, ex.stack(copy)[-1]).set(1, 0.74)
s.frame_set(6)
assert abs(obj.scale[0] - 1.7) < 1e-4 and abs(copy.scale[0] - 0.7) < 1e-4
assert abs(animation.resolve(row(dup), color2).values()[1] - 0.74) < 1e-4
assert abs(animation.resolve(row(extra), color2).values()[1] - 0.74) > 0.01
native = obj.driver_add("rotation_euler", 1)
native.driver.expression = "frame/100"
try:
    link(extra, "R", 1, 7)
    raise AssertionError("Clobbered user driver")
except ValueError:
    pass
assert native.driver.expression == "frame/100"
path = WORK / "controls.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(path))
bpy.ops.wm.open_mainfile(filepath=str(path))
s = bpy.context.scene
s.frame_set(5)
check(c, "P", [-3, 1, 0])
check(a, "T", [50])
check(dup, "S", [70, 100 * old_y, 100])
ex.change(s, row(extra), "ctrl:" + scale[1]["id"], "delete")
s.frame_set(10)
assert abs(row(extra).obj.scale[1] - 1.5) < 1e-4
assert animation.channels(row(extra))["S"].times() == [0, 10]
engine.delete(s, row(b))
assert not animation.channels(row(c))["P"].drivers()
assert ctrl(5).values() == [1]
engine.delete(s, row(main))
assert not animation.channels(row(a))["T"].drivers()
assert not animation.resolve(row(a), color).drivers()
s.frame_set(22)
print("EXPRESSIONS PASS", flush=True)
ba.unregister()
