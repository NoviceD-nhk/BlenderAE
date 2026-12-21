# SPDX-License-Identifier: GPL-3.0-or-later
"""Render real alpha edges. Scrubbing (in either direction) must not become an echo."""

import os
import sys
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import animation, engine, layer_stack, motion_blur

WORK = Path(os.environ.get("BAE_TEST_DIR", ROOT / ".work"))
ba.register()
width, height = 160, 96
s = engine.new_scene(width=width, height=height, duration=15)
bpy.context.window.scene = s
s.eevee.taa_render_samples = 2
s.render.dither_intensity = 0


def keys(obj, path="location", axis=0, values=(-2, 2, 2)):
    for frame, val in zip((9, 11, 14), values):
        getattr(obj, path)[axis] = val
        obj.keyframe_insert(data_path=path, frame=frame, index=axis)
    for fc in animation.bag(obj).fcurves:
        for k in fc.keyframe_points:
            k.interpolation = "LINEAR"


def load(path):
    image = bpy.data.images.load(str(path), check_existing=False)
    pixels = np.asarray(image.pixels[:]).reshape(height, width, 4)
    bpy.data.images.remove(image)
    assert np.isfinite(pixels).all()
    return pixels[:, :, 3]


def render(frame):
    s.frame_set(frame)
    s.render.filepath = str(WORK / "shutter.png")
    bpy.ops.render.render(write_still=True, scene=s.name)
    assert s.frame_current == frame
    return load(s.render.filepath)


def soft(image, y):
    strip = image[y]
    return np.count_nonzero((strip > 0.04) & (strip < 0.96))


def measure(image, label, moving=True):
    red, green = soft(image, 72), soft(image, 24)
    print("TEST", label, red, green, flush=True)
    assert red > 22 if moving else red <= 3
    assert green <= 3


uid = engine.create(s, "SOLID", "测试", size=(1.25, 1.25), color=(1, 0, 0, 1)).name
other = engine.create(s, "SOLID", "对照", size=(1.25, 1.25), color=(0, 1, 0, 1))
other.obj.location.y = -1.5
keys(other.obj)
test = s.bae.layers[uid]
test.obj.location.y = 1.5
keys(test.obj)
assert not layer_stack.current(s) and s.bae.motion_blur_master and not test.motion_blur
original = render(10)
measure(original, "untouched", False)
test.motion_blur = True
layer_stack.sync(s)
assert s.get(motion_blur.TAG) and s.render.use_motion_blur
assert [v.use_motion_blur for v in layer_stack.layers(s).values()] == [True, False]
blurred = render(10)
measure(blurred, "only upper layer")
assert abs(blurred[72].sum() - original[72].sum()) < 0.2
assert np.allclose(blurred[24], original[24], atol=0.02)
measure(render(13), "stopped", False)
assert np.allclose(render(10), blurred, atol=0.01)
s.render.motion_blur_shutter = 0
measure(render(10), "zero shutter", False)
s.render.motion_blur_shutter = 0.5
s.bae.motion_blur_master = False
layer_stack.sync(s)
assert test.motion_blur and not layer_stack.current(s) and not s.get(motion_blur.TAG)
assert not s.render.use_motion_blur and s.eevee.motion_blur_steps == 1
assert np.array_equal(original, render(10))
s.bae.motion_blur_master = True
layer_stack.sync(s)
copy = engine.duplicate(s, s.bae.layers[uid])
assert copy.motion_blur
engine.delete(s, copy)
layer_stack.sync(s)
project = str(WORK / "图层运动模糊.blend")
bpy.ops.wm.save_as_mainfile(filepath=project, copy=True, relative_remap=False)
bpy.ops.wm.open_mainfile(filepath=project, use_scripts=False)
s = bpy.context.scene
test = s.bae.layers[uid]
assert test.motion_blur and s.bae.motion_blur_master
measure(render(10), "reloaded")
s.render.compositor_device = "CPU"
s.render.filepath = str(WORK / "shutter-####")
s.frame_start, s.frame_end = 10, 12
s.frame_set(0)
bpy.ops.render.render(animation=True, scene=s.name)
assert s.frame_current == 0
measure(load(WORK / "shutter-0010.png"), "animation start")
assert 8 < soft(load(WORK / "shutter-0011.png"), 72) < 20
measure(load(WORK / "shutter-0012.png"), "animation stop", False)
s.frame_step = 2
s.render.compositor_device = "GPU"
bpy.ops.render.render(animation=True, scene=s.name)
measure(load(WORK / "shutter-0010.png"), "stepped animation start")
measure(load(WORK / "shutter-0012.png"), "stepped animation stop", False)
s.frame_step = 1
s.frame_start, s.frame_end = 0, 14
s.frame_set(10)
test.obj.animation_data_clear()
test.obj.location.x = 0
parent = engine.create(s, "NULL", "驱动")
test = s.bae.layers[uid]
test.obj.parent = parent.obj
keys(parent.obj)
measure(render(10), "parent")
test.obj.parent = None
keys(test.obj, "rotation_euler", 2, (-1.2, 1.2, 1.2))
s.frame_set(10)
part = next(p for p in layer_stack.layout(s) if p.row == test)
assert len(motion_blur.trajectory(s, part.row)) == motion_blur.SAMPLES
assert soft(render(10), 80) > 6
test.obj.animation_data_clear()
test.obj.rotation_euler.z = 0
keys(test.obj, "scale", 0, (0.1, 1.9, 1.9))
assert soft(render(10), 72) >= 6
test.obj.animation_data_clear()
test.obj.scale.x = 1
keys(s.camera)
assert soft(render(10), 72) > 22
s.camera.animation_data_clear()
s.camera.location.x = 0
test.motion_blur = False
layer_stack.sync(s)
assert not layer_stack.current(s)
cube = engine.create(s, "CUBE", "三维图层")
keys(cube.obj)
cube.motion_blur = True
layer_stack.sync(s)
assert any(v.use_motion_blur for v in layer_stack.layers(s).values())
assert not any(v.use_pass_vector for v in layer_stack.layers(s).values())
assert not s.view_layers[0].use_pass_vector
assert s.eevee.motion_blur_steps == 1
assert soft(render(10), 48) > 20
assert soft(render(13), 48) < 5
cube.motion_blur = False
layer_stack.sync(s)
assert not layer_stack.current(s) and not layer_stack.layers(s)
assert not s.render.use_motion_blur
s.render.use_motion_blur = True
s.eevee.motion_blur_steps = 3
test = s.bae.layers[uid]
test.motion_blur = True
layer_stack.sync(s)
assert s.render.use_motion_blur and s.eevee.motion_blur_steps == 3
s.bae.motion_blur_master = False
layer_stack.sync(s)
assert not s.render.use_motion_blur and s.eevee.motion_blur_steps == 3
test.motion_blur = False
s.bae.motion_blur_master = True
layer_stack.sync(s)
assert s.render.use_motion_blur and s.eevee.motion_blur_steps == 3
assert motion_blur.TAG not in s

# Once saved, the render must rely on native view-layer switches alone.
ba.unregister()
bpy.ops.wm.open_mainfile(filepath=project, use_scripts=False)
s = bpy.context.scene
assert not hasattr(bpy.types.Scene, "bae")
assert [v.use_motion_blur for v in s.view_layers if v.use] == [True, False]
measure(render(7), "native static", False)
measure(render(10), "native motion")
measure(render(13), "native stop", False)
s.render.motion_blur_shutter = 0.25
assert 7 < soft(render(10), 72) < 19
print("SHUTTER PASS", flush=True)
