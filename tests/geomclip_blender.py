# SPDX-License-Identifier: GPL-3.0-or-later
"""Cross-size transfer and independent copies of geometry and material effects."""

import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import numpy as np
from frame_probe import FrameProbe

from blender_ae import (
    catalog,
    clip_store,
    engine,
    fx_clip,
    fx_stack,
    layerfx,
    liquify,
    materials,
    model,
    warp,
)
from blender_ae import fx_geometry as geo

p = FrameProbe("geomclip", 128, 72, 2)
s = p.scene
C = bpy.context
v = s.bae
layers = v.layers
a = engine.create(s, "SOLID", "原图", size=(4, 2)).name
b = engine.create(s, "SOLID", "目标", size=(8, 3)).name
r = layers[a]
dst = layers[b]


def pts(r, t):
    s.frame_set(t)
    return np.array([v.co[:] for v in r.obj.evaluated_get(C.evaluated_depsgraph_get()).data.vertices])


def remove(r):
    for n in list(geo.entries(r.obj)):
        materials.change(r.obj, geo.key(n), "delete")


def first(m):
    return next(materials.mod_controls(m))[1]


for code in ("E07.16", "E07.09", "E07.00", "E07.21", "E07.19"):
    m = catalog.apply(s, r, code)
    kind = layerfx.kind_of(m)
    print("SOURCE", code, kind, flush=True)
    if kind == "MESH_WARP":
        warp.resize(m, 6, 4, 4)
        ch = warp.channel(m, 17 * 5)
        ch.insert(0)
        ch.set(0, 0.24)
        ch.set(1, -0.03)
        ch.insert(24)
    elif kind == "LIQUIFY":
        data = liquify.read(m)
        data[42:76, 59:83, :2] = (0.1, -0.05)
        liquify.write(m, data)
    else:
        ch = first(m)
        ch.insert(0)
        ch.set(0, -1.24)
        ch.insert(24)
    shader = catalog.apply(s, r, "E06.20")
    shader.inputs["曝光度"].default_value = 1.0
    model.select(s, r)
    fx_stack.run(C, "all")
    assert len(fx_stack.nodes(s, r)) == 2
    fx_stack.run(C, "copy")
    clip_store.before_save()
    s.frame_set(3)
    model.select(s, dst)
    fx_stack.run(C, "paste")
    m2, extra = geo.entries(dst.obj)
    assert len(fx_stack.nodes(s, dst)) == 2
    assert extra.inputs["曝光度"].default_value == 1.0
    assert m.node_group != m2.node_group
    if kind in {"LIQUIFY", "MESH_WARP"}:
        assert warp.data_object(m.node_group) != warp.data_object(m2.node_group)
    for t in (0, 12, 24):
        diff = np.max(abs(pts(dst, t + 3) - pts(r, t) * (2, 1.5, 1)))
        print("DIFF", t, diff, flush=True)
        assert diff < 0.0001
    fx_stack.run(C, "duplicate")
    allitems = list(geo.entries(dst.obj))
    assert len(allitems) == 4
    if kind == "MESH_WARP":
        assert warp.channel(allitems[1], 17 * 5).times() == [3.0, 27.0]
    fx_stack.run(C, "delete")
    assert len(list(geo.entries(dst.obj))) == 2
    fx_stack.focus(s.bae, dst, [geo.key(m2)])
    fx_stack.run(C, "reset")
    restored = pts(dst, 27)
    assert np.max(abs(restored[:, 0])) <= 4.0001
    assert np.min(restored[:, 0]) < -3.9999
    if kind == "MESH_WARP":
        assert not warp.channel(m2, 17 * 5).times()
        assert warp.channel(m, 17 * 5).times() == [0, 24]
    elif kind == "LIQUIFY":
        assert np.max(abs(liquify.read(m2))) == 0
    else:
        assert np.allclose(first(m2).values(), (-4, 1.5))
        assert not first(m2).times()
    fx_stack.run(C, "paste")
    assert len(list(geo.entries(dst.obj))) == 2
    fx_clip.clear()
    remove(r)
    remove(dst)
    assert not [o for o in bpy.data.objects if o.name.startswith("变形控制点")]

engine.delete(s, layers[a])
engine.delete(s, layers[b])
s.frame_set(0)
shape = engine.create(s, "ELLIPSE", "几何投影", size=(3, 3))
m = catalog.apply(s, shape, "E15.08")
print("Geometry", m, flush=True)
assert geo.geometry(m)
fields = {ch.label: ch for tag, ch in materials.mod_controls(m)}
fields["距离"].set(0, 22)
fields["方向"].set(0, 90)
frame = p.render()
model.select(s, shape)
fx_stack.run(C, "all")
fx_stack.run(C, "duplicate")
assert len(list(geo.entries(shape.obj))) == 2
(copy,) = fx_stack.nodes(s, shape)
second = {ch.label: ch for tag, ch in materials.mod_controls(copy)}
second["方向"].set(0, -90)
left = p.render()
print("Diff", abs(frame - left).max(), flush=True)
assert abs(frame - left).max() > 0.12
fields = {ch.label: ch for tag, ch in materials.mod_controls(m)}
fields["柔和度"].set(0, 4)
second["柔和度"].set(0, 4)
assert len(pts(shape, 0)) < 100000
p.finish("geomclip")
