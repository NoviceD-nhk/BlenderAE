# SPDX-License-Identifier: GPL-3.0-or-later
"""Orthographic camera isolation, compositing order and editable transforms in real renders."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe, WORK
from blender_ae import (
    animation, blending, compositions, engine, layer_space, layer_stack, materials, model, motion_blur,
)

probe = FrameProbe("layerspace", 160, 96, 4)
s = probe.scene
rows = s.bae.layers
cam = s.camera


def toggle(row):
    result = layer_space.toggle(s, row)
    engine.refresh(s)
    return result


def near(x, y, eps=0.008):
    assert np.max(np.abs(x - y)) <= eps, (x, y) if x.size < 10 else np.max(np.abs(x - y))


def center(pixels):
    return pixels[48, 80, :3]


red, green, blue = np.eye(3)
bg = engine.create(s, "SOLID", "底图", color=(*blue, 1)).name
frame = probe.image(red=1, green=0, blue=0, alpha=(np.abs(probe.x - 0.5) > 0.42).astype(np.float32))
uid = frame.name
o = frame.obj
assert not frame.is_2d and not layer_stack.current(s)
assert not layer_space.supported(next(r for r in rows if r.kind == "CAMERA"))
original = probe.render(0)
cam.location.x = 2
assert np.mean(abs(original - probe.render())) > 0.01
cam.location.x = 0
s.frame_set(0)
assert toggle(frame)
assert animation.channels(frame)["P"].indices == (0, 1)
assert animation.channels(frame)["R"].indices == (2,)
# A separate antialiased pass can round a filtered alpha edge by a
# few 8-bit levels. The interior and the camera-invariance test are exact.
reference = probe.render()
near(reference, original, 3.1 / 255)
near(reference[4:-4, 3:8], original[4:-4, 3:8], 0)
# A change in Blender's native output panel should not resize just the background.
s.render.resolution_percentage = 50
probe.w, probe.h = 80, 48
half = probe.render()
assert s[layer_space.STAGE].render.resolution_percentage == 50
near(half[24, 2, :3], red)
near(half[24, 8, :3], blue)
s.render.resolution_percentage = 100
probe.w, probe.h = 160, 96
cam.location = (9, 8, 4)
cam.rotation_euler = (0.18, -0.12, 0.3)
cam.data.lens = 85
cam.data.shift_x = 0.18
cam.data.dof.use_dof = True
cam.data.dof.focus_distance = 1
pixels = probe.render()
near(pixels[4:-4, 3:8], reference[4:-4, 3:8], 0)
assert pixels[48, 80, 3] == 0
cam.data.dof.use_dof = False
cam2 = engine.create(s, "CAMERA", "切换机位")
cam2.obj.data.type = "ORTHO"
cam2.obj.data.ortho_scale = 3.5
cam2.obj.location.x = 3.1
cam2.obj.rotation_euler.z = 0.62
second = cam2.name
near(probe.render()[4:-4, 3:8], reference[4:-4, 3:8], 0)
engine.delete(s, rows[second])
cam.location, cam.rotation_euler = (0, 0, 10), (0, 0, 0)
cam.data.lens, cam.data.shift_x = 36, 0
print("TEST fixed transparent frame, lens shift, focus and camera changes", flush=True)

# Ordinary 2D rows share a pass, even after their original depth order is reversed.
s.frame_set(0)
model.select(s, rows[bg])
assert toggle(rows[bg])
assert len(layer_stack.layout(s)) == len(s[layer_space.STAGE].view_layers) == 1
near(center(probe.render()), blue)
near(probe.render()[48, 2, :3], red)
model.reorder(s, direction=-1)
engine.refresh(s)
near(probe.render()[48, 2, :3], blue)
model.reorder(s, direction=1)
engine.refresh(s)
near(probe.render()[48, 2, :3], red)
assert not toggle(rows[bg])
engine.delete(s, rows[bg])
# Place a 3D layer physically closer than the frame. Stack order wins.
cube = engine.create(s, "CUBE", color=(*green, 1))
cube_id = cube.name
cube.obj.location.z = 4
cube.obj.scale.x = 4.2
materials.set_accepts_lights(cube, False)
near(probe.render()[48, 2, :3], green)
model.reorder(s, direction=1)
engine.refresh(s)
near(probe.render()[48, 2, :3], red)
near(center(probe.render()), green)
print("TEST 2D / 3D layer ordering", flush=True)

engine.delete(s, rows[cube_id])
assert not toggle(rows[uid])
assert not s.get(layer_space.STAGE) and not layer_stack.current(s)
engine.delete(s, rows[uid])
assert not any(x.get(layer_space.HELPER) for x in bpy.data.scenes)
assert not any(x.name.startswith("二维变换") for x in bpy.data.objects)

cube = engine.create(s, "CUBE", "立方体", color=(0.2, 0.69, 0.48, 1))
obj = cube.obj
uid = cube.name
obj.rotation_euler = (0.12, 0.2, 0.34)
for f, pos in ((1, (-0.8, 0, 0)), (6, (0, 0, 0)), (11, (0.8, 0, 4))):
    obj.location = pos
    obj.keyframe_insert(data_path="location", frame=f)
action = obj.animation_data.action
lamp = engine.create(s, "LIGHT").obj
s.frame_set(6)
model.select(s, rows[uid])
lit = probe.render(6)
assert toggle(rows[uid])
pose = layer_space.transform(rows[uid])
channels = animation.channels(rows[uid])
assert channels["R"].indices == (0, 1, 2) and channels["P"].indices == (0, 1)
assert channels["P"].times() == [1, 6, 11]
assert not any(fc.array_index == 2 for fc in channels["P"].fcurves())
a = probe.render(6)
near(center(a), np.array((0.2, 0.69, 0.48)))
lamp.data.energy = 0
cam.location.x = 3
cam.data.lens = 19
near(probe.render(6), a, 0)
assert abs(probe.render(11)[:, :, 3].sum() - a[:, :, 3].sum()) < 3
channels["R"].set(0, 58)
b = probe.render(6)
assert np.mean(abs(a - b)) > 0.001
materials.add(obj, "INVERT")
near(center(probe.render(6)), 1 - center(a))
for n in materials.effects(obj):
    materials.change(obj, n["bae_fx"], "delete")
cam.location.x = 0
cam.data.lens = 36
lamp.data.energy = 700
assert not toggle(rows[uid])
assert materials.accepts_lights(rows[uid]) and obj.animation_data.action == action
assert animation.channels(rows[uid])["P"].indices == (0, 1, 2)
s.frame_set(11)
assert obj.location.z == 4
assert toggle(rows[uid])
near(probe.render(6), b)
print("TEST model rotate, unlit, scale independent of Z, two animation states", flush=True)

clone = engine.duplicate(s, rows[uid])
other = clone.name
assert clone.is_2d and layer_space.transform(clone) != pose
assert layer_space.transform(clone).animation_data.action != pose.animation_data.action
assert not toggle(clone)
assert materials.accepts_lights(clone)
assert rows[uid].is_2d and obj["bae_unlit"]
engine.delete(s, rows[other])
path = str(WORK / "二维画布.blend")
bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, relative_remap=False)
bpy.ops.wm.open_mainfile(filepath=path)
probe.scene = s = bpy.context.scene
rows = s.bae.layers
near(probe.render(6), b)
assert rows[uid].is_2d and not toggle(rows[uid])
assert materials.accepts_lights(rows[uid])
engine.delete(s, rows[uid])
assert not s.get(layer_space.STAGE) and not layer_stack.current(s) and len(s.view_layers) == 1
print("TEST duplicate, reload and release", flush=True)


# A hidden matte is still rendered through its own orthographic view.
cam = s.camera
filling = engine.create(s, "SOLID", "色块", color=(*green, 1)).name
type_id = engine.create(s, "TEXT", "字形", text="AE").name
model.select_ids(s, [filling, type_id])
assert toggle(rows[type_id])
blending.set_matte(s, rows[filling], rows[type_id], "ALPHA")
alpha = probe.render(6)
assert 0.002 < alpha[..., 3].mean() < 0.2
cam.location.y = 5
near(probe.render(6), alpha, 0)
engine.delete(s, rows[type_id])
cam.location.y = 0
engine.delete(s, rows[filling])
from blender_ae import paths

card = engine.create(s, "SOLID", "蒙版", size=(4, 4), color=(*green, 1))
paths.append(card, [(-1, -1), (1, -1), (1, 1), (-1, 1)])
anchor = animation.channels(card)["A"]
anchor.set(0, 0.4)
anchor.insert(0)
s.frame_set(0)
assert toggle(card)
channels = animation.channels(card)
assert channels["A"].times() == [0]
channels["A"].set(0, 0.8)
channels["A"].insert(8)
b = probe.render(8)
assert 0.05 < b[..., 3].mean() < 0.09
assert not toggle(card)
s.frame_set(8)
assert anchor.times() == [0] and abs(anchor.values()[0] - 0.4) < 0.001
assert toggle(card)
near(probe.render(8), b, 0)
assert animation.channels(card)["A"].times() == [0, 8]
engine.delete(s, card)
print("TEST text matte, local mask and independent pivot", flush=True)

# Camera motion alone cannot blur a canvas layer. Motion of the layer can.
card = engine.create(s, "SOLID", size=(1.25, 1.25), color=(*green, 1))
card.motion_blur = True
assert toggle(card)
for frame, x in ((9, -2), (11, 2)):
    cam.location.x = x
    cam.keyframe_insert(data_path="location", index=0, frame=frame)
static = probe.render(10)[48, :, 3]
assert not motion_blur.samples(s, card)
assert np.count_nonzero((static > 0.04) & (static < 0.96)) < 4
pos = animation.channels(card)["P"]
for frame, x in ((9, -2), (11, 2)):
    pos.set(0, x)
    pos.insert(frame)
motion = probe.render(10)[48, :, 3]
assert motion_blur.samples(s, card)
assert s[layer_space.STAGE].eevee.motion_blur_steps == motion_blur.STEPS
print("TEST shutter width", np.count_nonzero((motion > 0.04) & (motion < 0.96)), flush=True)
assert np.count_nonzero((motion > 0.04) & (motion < 0.96)) > 20
cam.animation_data_clear()
cam.location.x = 0
card.motion_blur = False
engine.refresh(s)
s.frame_set(9)
print("TEST motion blur follows layer only", flush=True)

# Retiming in a precomposition must act on the occurrence's control.
key = card.name
inside = probe.render(9)
placed = compositions.nest(s, "带二维动画的预合成")
assert placed.kind == "FLAT" and placed.source.bae.layers[key].is_2d
assert toggle(placed)
left = probe.render(9)
assert abs(left[..., 3] - inside[..., 3]).mean() < 0.008
cam.location.x = 3
near(probe.render(9), left, 0)
right = probe.render(11)
assert np.argmax(right[48, :, 3]) - np.argmax(left[48, :, 3]) > 40
engine.delete(s, placed)
cam.location.x = 0
assert not layer_stack.current(s)
print("TEST nested 2D animation and an independent precomp on the canvas", flush=True)

probe.finish("layerspace")
