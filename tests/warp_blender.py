"""Evaluate Coons surfaces and their native animation data across duplication and save/load."""

import os
import sys
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import animation, catalog, engine, materials, warp

WORK = Path(os.environ.get("BAE_TEST_DIR", ROOT / ".work"))
ba.register()
s = engine.new_scene(width=200, height=128, duration=100)
bpy.context.window.scene = s


def positions(row, frame):
    s.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    mesh = row.obj.evaluated_get(dg).data
    return np.array([v.co[:] for v in mesh.vertices])


def mod(row):
    return next(materials.modifiers(row.obj))


r = engine.create(s, "SOLID", "测试", size=(4, 2))
uid = r.name
m = catalog.apply(s, r, "E07.00")
controls = list(materials.mod_controls(m))
assert len(controls) == 13 and controls[-1][1].choices == ("生硬", "正常", "松散", "液态")
rest = positions(r, 0)
assert len(rest) == 33 * 33
assert np.max(abs(rest * 32 - np.round(rest * 32))) < 0.0001
tag, ch = controls[1]
ch.set(1, 0.25)
result = positions(r, 1)
u = (rest[:, 0] + 2) / 4
v = (1 - rest[:, 1]) / 2
assert np.max(abs(result[:, 0] - rest[:, 0])) < 1e-5
assert np.max(abs(result[:, 1] - rest[:, 1] + 0.75 * 3 * u * (1 - u) ** 2 * (1 - v))) < 1e-5
materials.change(r.obj, "m:" + m.name, "delete")
m = catalog.apply(s, r, "E07.21")
assert not s.compositor_effects[:]
assert len(list(warp.points(m))) == 25 + 4
assert len(list(warp.curves(m))) == 40
rest2 = positions(r, 0)
assert np.allclose(rest, rest2, atol=0.0001)
ch = warp.channel(m, 60)
ch.insert(0)
ch.set(0, 0.23)
ch.set(1, 0.32)
ch.insert(30)
tan = warp.channel(m, 62)
tan.set(1, -0.36)
obj = warp.data_object(m.node_group)
assert not obj.users_scene
for frame in [0, 15, 30]:
    live = positions(r, frame)
    pts = [v.co.copy() for v in obj.data.vertices]
    expect = np.array([tuple(warp.evaluate(pts, 4, 4, x, y)) for x, y in zip(u, v)])
    assert np.allclose(live, expect, atol=2e-5), np.max(abs(live - expect))
    mask = (np.abs(rest[:, 0]) >= 1) | (np.abs(rest[:, 1]) >= 0.5)
    assert np.allclose(live[mask], rest[mask], atol=1e-5)
before = positions(r, 30)
dup = engine.duplicate(s, r).name
r = s.bae.layers[uid]
m = mod(r)
other = s.bae.layers[dup]
md = mod(other)
aux = warp.data_object(md.node_group)
assert aux != obj and aux.data != obj.data
assert animation.bag(aux.data) != animation.bag(obj.data)
warp.channel(md, 60).set(0, -0.7)
warp.channel(md, 60).insert(30)
assert np.max(abs(positions(other, 30) - before)) > 0.9
assert np.allclose(before, positions(r, 30), atol=1e-5)
warp.resize(m, 8, 8, 5)
assert np.allclose(before, positions(r, 30), atol=1e-5)
h = warp.channel(m, 5 * 40)
assert h.times() == [0, 30] and np.allclose(h.values(), (0.23, 0.32), atol=1e-5)
engine.delete(s, other)
assert len([o for o in bpy.data.objects if o.name.startswith("变形控制点")]) == 1
s.frame_set(15)
path = WORK / "grid.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(path))
bpy.ops.wm.open_mainfile(filepath=str(path))
s = bpy.context.scene
r = s.bae.layers[uid]
m = mod(r)
assert np.allclose(positions(r, 30), before, atol=1e-5)
materials.change(r.obj, "m:" + m.name, "delete")
m = catalog.apply(s, r, "E07.21")
warp.resize(m, 31, 31, 7)
assert len(list(warp.points(m))) == 1028
assert len(positions(r, 0)) == 129 * 129
assert np.isfinite(positions(r, 0)).all()
materials.change(r.obj, "m:" + m.name, "delete")
from blender_ae import deform, liquify

m = catalog.apply(s, r, "E07.19")
before = positions(r, 0)
params = {ch.label: ch for _, ch in materials.mod_controls(m)}
params["画笔大小"].set(0, 22)
old = liquify.read(m)
for mode in range(1, 11):
    params["工具"].set(0, mode)
    if mode >= 9:
        stamp = np.zeros_like(old)
        stamp[50:74, 48:62, 1] = 0.12
        liquify.write(m, stamp)
    original = liquify.read(m)
    tool = liquify.Stroke(m, (0, 0), (-0.27, 0))
    tool.move((0.3, 0.1))
    assert np.max(abs(liquify.read(m) - original)) > 0.0005, mode
    assert np.isfinite(positions(r, mode)).all()
    tool.cancel()
    assert np.allclose(liquify.read(m), original)
liquify.write(m, old)
params["工具"].set(0, 1)
tool = liquify.Stroke(m, (0, 0))
tool.move((0.24, 0))
params["扭曲百分比"].set(0, 0)
params["扭曲百分比"].insert(0)
assert np.allclose(positions(r, 0), before)
params["扭曲百分比"].set(0, 100)
params["扭曲百分比"].insert(20)
after = positions(r, 20)
assert np.max(abs(after - before)) > 0.05
assert np.max(abs((after + before) / 2 - positions(r, 10))) < 0.0001
deform.mask(r, [(-1.8, -1), (0, -1), (0, 1), (-1.8, 1)])
params["冻结区域蒙版"].set(0, 2)
liquify.write(m, old)
tool = liquify.Stroke(m, (0, 0))
tool.move((0.1, 0))
result = liquify.read(m)
assert np.allclose(result[:, 12:60, :], 0)
assert result.max() > 0.02
print("WARP PASS", flush=True)
ba.unregister()
