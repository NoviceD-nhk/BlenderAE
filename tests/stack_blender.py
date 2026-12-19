"""Verify evaluation order, edits, keyframes, duplicate, split and save/reload."""

import sys
from os import environ
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import blending, catalog, deform, engine, materials

work = Path(environ.get("BAE_TEST_DIR", str(ROOT / ".work")))
ba.register()
s = engine.new_scene(width=120, height=96, duration=80)
bpy.context.window.scene = s
s.eevee.taa_render_samples = 4
s.render.dither_intensity = 0
s.render.filepath = str(work / "stack.png")
unit = 10 / 120
engine.create(s, "SOLID", "背景", color=(0.03, 0.14, 0.55, 1))
r = engine.create(s, "RECT", "前景", size=(6, 5), color=(0.94, 0.42, 0.1, 1))
bg = s.bae.layers[1]
uid = r.name
obj = r.obj


def render(frame=0):
    engine.refresh(s)
    s.frame_set(frame)
    bpy.ops.render.render(write_still=True, scene=s.name)
    img = bpy.data.images.load(s.render.filepath, check_existing=False)
    img.colorspace_settings.name = "Non-Color"
    data = np.array(img.pixels[:]).reshape(96, 120, 4)
    bpy.data.images.remove(img)
    assert np.isfinite(data).all()
    return data


def assert_native(ob):
    assert not s.compositor_effects[:]
    assert all(link.is_valid for link in materials.tree_for(ob).links)
    assert all(not materials.edited(n) for n in materials.effects(ob)), [
        (n.label, materials.edited(n)) for n in materials.effects(ob)
    ]
    assert all(link.is_valid for n in materials.effects(ob) for link in n.node_tree.links)


def set_param(n, key, value):
    n.inputs[key].default_value = value


base = render()
check = catalog.apply(s, r, "E09.11")
set_param(check, "缩放", 8)
pattern = render()
blur = catalog.apply(s, r, "E02.11")
set_param(blur, "模糊度", 16)
assert_native(obj)
now = render()
print("Pattern after blur", pattern[28:68, 35:85, 0].std(), now[28:68, 35:85, 0].std(), flush=True)
assert now[28:68, 35:85, 0].std() < 0.65 * pattern[28:68, 35:85, 0].std()
set_param(check, "缩放", 3)
other = render()
assert abs(now - other).mean() > 0.01
materials.change(obj, blur["bae_fx"], "up")
assert_native(obj)
set_param(check, "缩放", 8)
earlier = render()
assert np.abs(earlier - pattern).mean() < 0.006
materials.change(obj, blur["bae_fx"], "down")
assert abs(render() - now).mean() < 0.001
materials.change(obj, check["bae_fx"], "toggle")
assert abs(base - render()).mean() < 0.005
materials.change(obj, check["bae_fx"], "delete")
materials.change(obj, blur["bae_fx"], "delete")
print("ORDER PASS", flush=True)
shadow = catalog.apply(s, r, "E15.08")
set_param(shadow, "不透明度", 100)
set_param(shadow, "方向", 90)
dist = next(ch for _, ch in materials.fx_controls(shadow) if ch.label == "距离")
dist.set(0, 3)
dist.insert(0)
dist.set(0, 15)
dist.insert(10)
mask = deform.mask(r, [(-1, -1), (1, -1), (1, 1), (-1, 1)])
set_param(mask, "反转", 1)
assert_native(obj)
f0 = render()
f10 = render(10)
print("SHADOW ANIM", f0[48, 106], f10[48, 106], flush=True)
assert f0[48, 106, 2] > 0.5 and f10[48, 106, 2] < 0.02
assert f0[48, 60, 2] > 0.5 and f10[48, 60, 2] < 0.02
# Edit a mask point after adding the shadow. Its sampled copy must update too.
for i in (0, 3):
    mask.inputs[i].default_value[0] = -2
assert render(10)[48, 60, 2] > 0.5
deform.remove(r, "PEN")
plain = render(10)
assert plain[48, 60, 0] > 0.95
bg.enabled = False
set_param(shadow, "不透明度", 50)
obj.color[3] = 0.5
transparent = render(10)
print("LAYER ALPHA", transparent[48, 60, 3], transparent[48, 106, 3], flush=True)
assert abs(transparent[48, 60, 3] - 0.5) < 0.01 and abs(transparent[48, 106, 3] - 0.25) < 0.01
bg.enabled = True
obj.color[3] = 1
set_param(shadow, "不透明度", 100)
invert = catalog.apply(s, r, "E04.06")
assert_native(obj)
assert render(10)[48, 106, 0] > 0.95
materials.change(obj, invert["bae_fx"], "up")
assert_native(obj)
assert render(10)[48, 106, 0] < 0.02
materials.change(obj, invert["bae_fx"], "delete")
assert abs(plain - render(10)).mean() < 0.002
# A copy owns its effects and the drivers that grow its local bounds.
clone = engine.duplicate(s, r)
subject = clone.obj
copy = materials.effects(subject)[0]
ctrl = next(ch for _, ch in materials.fx_controls(copy) if ch.label == "距离")
ctrl.disable()
ctrl.set(0, 2)
assert dist.times() == [0, 10]
orig = s.bae.layers[uid]
orig.enabled = False
assert render(10)[48, 106, 2] > 0.5
clone.enabled = False
orig.enabled = True
assert np.abs(render(10) - plain).mean() < 0.002
blending.set_blend(obj, "SCREEN")
blending.set_blend(obj, "NORMAL")
assert np.abs(render(10) - plain).mean() < 0.002
name = s.name
save = str(work / "stack_test.blend")
bpy.ops.wm.save_as_mainfile(filepath=save, copy=True, compress=True)
bpy.ops.wm.open_mainfile(filepath=save, use_scripts=False)
s = bpy.data.scenes[name]
bpy.context.window.scene = s
assert np.abs(render(10) - plain).mean() < 0.002
assert_native(s.bae.layers[uid].obj)
print("STACK PASS", flush=True)
ba.unregister()
