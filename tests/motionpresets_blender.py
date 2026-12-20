# SPDX-License-Identifier: GPL-3.0-or-later
"""Anchor reference frames, preserving the image, and normalized easing transfer."""

import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import FrameProbe

from blender_ae import animation, engine, keys, model, motion

p = FrameProbe("motionpresets")
s = p.scene
C = bpy.context
l = s.bae.layers
a = engine.create(s, "RECT", "左", size=(2.0, 1.0)).name
b = engine.create(s, "RECT", "右", size=(1.5, 1.5)).name
ox, oy = l[a].obj, l[b].obj
ox.location = (-1.8, 1.0, -0.2)
ox.rotation_euler = (0.0, 0.1, 0.3)
ox.scale = (1.25, 0.6, 1.0)
oy.location = (2.8, 0.0, 0.5)
oy.rotation_euler = (0.08, 0.0, 0.0)
oy.scale = (-1.0, 1.0, 1.0)
model.select_ids(s, [b, a])


def verify(mode, idx):
    def world():
        C.view_layer.update()
        dg = C.evaluated_depsgraph_get()
        vertices = []
        for o in (ox, oy):
            eo = o.evaluated_get(dg)
            vertices.extend(eo.matrix_world @ v.co for v in eo.data.vertices)
        return np.array(vertices)

    orig = world()
    camera = s.camera
    if mode == "GROUP":
        xs, ys, _ = zip(*(world_to_camera_view(s, camera, Vector(v)) for v in orig))
        tx = min(xs) + (max(xs) - min(xs)) * (idx % 3) / 2
        ty = max(ys) - (max(ys) - min(ys)) * (idx // 3) / 2
    else:
        tx = (idx % 3) / 2
        ty = 1 - (idx // 3) / 2
    s.bae.anchor_range = mode
    motion.snap(C, idx)
    new = world()
    print(mode, idx, np.max(np.abs(orig - new)), flush=True)
    assert np.allclose(orig, new, atol=1.0e-4)
    if mode != "LAYER":
        for obj in [ox, oy]:
            co = world_to_camera_view(s, camera, obj.matrix_world.translation)
            assert np.allclose(co[:2], [tx, ty], atol=1.0e-4), (co, tx, ty)


verify("LAYER", 0)
verify("LAYER", 4)
s.camera.data.type = "ORTHO"
verify("GROUP", 2)
verify("COMP", 5)
s.camera.data.type = "PERSP"
verify("COMP", 0)
verify("GROUP", 7)
verify("LAYER", 4)
oy.parent = ox
oy.matrix_parent_inverse = ox.matrix_world.inverted()
verify("GROUP", 4)
verify("LAYER", 4)
model.select(s, l[a])
ch = animation.channels(l[a])["A"]
ch.insert(1, 0)
s.frame_set(3)
verify("LAYER", 8)
assert len(ch.fcurves()) == 1 and ch.times() == [1, 3]

from blender_ae import motion_easing as easing

row = engine.create(s, "RECT", "缓动测试", size=(1.0, 1.0))
position = animation.channels(row)["P"]
rotation = animation.channels(row)["R"]
for t, v in [(1, 5.0), (10, -1.0)]:
    position.set(1, v)
    position.insert(t)
for t, v in [(7, -20.0), (63, 70.0)]:
    rotation.set(2, v)
    rotation.insert(t)
keys.highlight(s, {(row.name, "P", 1), (row.name, "P", 10)})
cfg = s.bae
cfg.ease_in = 81.75
cfg.ease_out = 27.5
cfg.ease_heights = (0.11, -0.12)
motion.shape_keys(s, "user")
cfg.ease_in, cfg.ease_out = 10.0, 10.0
cfg.ease_heights = (0.0, 0.0)
easing.pick(s)
print("吸取", cfg.ease_in, cfg.ease_out, cfg.ease_heights[:], flush=True)
assert np.allclose([cfg.ease_in, cfg.ease_out, *cfg.ease_heights], [81.75, 27.5, 0.11, -0.12], atol=1e-4)
easing.store(cfg, "升起")
assert len(cfg.motion_eases) == 1 and cfg.motion_eases[0].name == "升起"
easing.store(cfg, "加速", 0)
cfg.ease_in, cfg.ease_out = 33, 33
cfg.ease_heights = (0.0, 0.0)
keys.highlight(s, {(row.name, "R", 7), (row.name, "R", 63)})
easing.action(C, "apply", 0)
source = position.fcurves(1)[0]
dest = rotation.fcurves(2)[0]
for ratio in np.linspace(0, 1, 31):
    u = (source.evaluate(1 + ratio * 9) - 5) / -6
    a0, a1 = [f.co.y for f in dest.keyframe_points]
    v = (dest.evaluate(7 + ratio * 56) - a0) / (a1 - a0)
    assert abs(u - v) < 0.0001, (ratio, u, v)
assert rotation.times() == [7, 63]
motion.shape_keys(s, "auto")
assert all(pt.handle_left_type == "AUTO_CLAMPED" for pt in dest.keyframe_points)
easing.action(C, "remove", 0)
assert not cfg.motion_eases
p.finish("motionpresets")
