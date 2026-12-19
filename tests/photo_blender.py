"""Render packed lookup tables, impulse filters, bounds and timed controls."""

import os
import sys
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import catalog, color_tables, engine, materials
from blender_ae.timing import Span

WORK = Path(os.environ.get("BAE_TEST_DIR", ROOT / ".work"))
ba.register()
s = engine.new_scene(width=100, height=64, duration=120)
c = bpy.context
c.window.scene = s
s.eevee.taa_render_samples = 3
s.render.dither_intensity = 0
s.render.filepath = str(WORK / "photo.png")
s.render.film_transparent = True
s.render.image_settings.color_mode = "RGBA"
s.view_settings.view_transform = "Raw"
rgb = (0.06, 0.25, 0.82)
r = engine.create(s, "SOLID", "样本", size=(6, 4), color=(*rgb, 1))
uid = r.name


def render(t=0):
    s.frame_set(t)
    bpy.ops.render.render(write_still=True)
    pic = bpy.data.images.load(s.render.filepath, check_existing=False)
    pic.colorspace_settings.name = "Non-Color"
    data = np.array(pic.pixels[:]).reshape(64, 100, 4)
    bpy.data.images.remove(pic)
    assert np.isfinite(data).all()
    assert data[0, 0, 3] == 0
    return data


def remove():
    fx = materials.effects(r.obj)[-1]
    materials.change(r.obj, fx["bae_fx"], "delete")


def check(color, t=0):
    sample = render(t)[32, 50, :3]
    print("COLOR", sample.round(3), flush=True)
    assert np.allclose(sample, color, atol=0.014), (sample, color)


cube = WORK / "test.cube"
cube.write_text(
    "LUT_3D_SIZE 2\n" + "".join(f"{b} {1 - g} {a}\n" for b in range(2) for g in range(2) for a in range(2))
)
assert bpy.ops.bae.color_table("EXEC_DEFAULT", uid=uid, kind="LUT", filepath=str(cube)) == {"FINISHED"}
n = materials.effects(r.obj)[-1]
n.inputs["取样空间"].default_value = 2
assert next(k.image for k in n.node_tree.nodes if k.get("bae_table_tap")).packed_file
check([0.82, 0.75, 0.06])
cube.unlink()
path = WORK / "lut.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(path))
bpy.ops.wm.open_mainfile(filepath=str(path))
s = c.scene
r = s.bae.layers[uid]
check([0.82, 0.75, 0.06])
remove()
assert not any(i.get("bae_table") for i in bpy.data.images)
amp = WORK / "test.amp"
amp.write_bytes(bytes(range(255, -1, -1)))
n = catalog.apply(s, r, "E06.28")
color_tables.apply(n, *color_tables.read(amp, "AMP"))
n.inputs["取样空间"].default_value = 2
check(1 - np.array(rgb))
amp.write_bytes(b"bad")
try:
    color_tables.read(amp, "AMP")
    raise AssertionError("accepted an invalid map")
except ValueError:
    pass
check(1 - np.array(rgb))
remove()
n = catalog.apply(s, r, "E21.02")
n.inputs["转换类型"].default_value = 1
a = render()[32, 50, :3]
assert min(a) > 0.1 and max(a) < 0.7
n = catalog.apply(s, r, "E21.02")
check(rgb)
remove()
remove()
n = catalog.apply(s, r, "E17.22")
check([1, 1, 1], 7)
check(rgb, 22)
check([1, 1, 1], 32)
n.inputs["闪光"].default_value = 2
assert render(7)[32, 50, 3] < 0.01
engine.change_span(s, r, Span.read(r).shift(15))
assert render(22)[32, 50, 3] < 0.01
check(rgb, 37)
engine.change_span(s, r, Span.read(r).shift(-15))
remove()
n = catalog.apply(s, r, "E13.09")
assert np.mean(abs(render(0) - render(1))) > 0.006
n.inputs["杂色动画速度"].default_value = 0
assert np.array_equal(render(0), render(7))
remove()
base = render()
n = catalog.apply(s, r, "E17.20")
a = render()
assert 0 < a[:, :, 3].sum() < base[:, :, 3].sum() * 0.96
remove()
n = catalog.apply(s, r, "E21.04")
n.inputs["像素"].default_value = 8
blur = catalog.apply(s, r, "E02.11")
blur.inputs["模糊度"].default_value = 12
blur.inputs["重复边缘像素"].default_value = False
a = render()
print("BOUNDS", base[:, 16, 3].sum(), a[:, 16, 3].sum(), flush=True)
assert a[:, 16, 3].sum() > base[:, 16, 3].sum() + 0.2
remove()
remove()
engine.delete(s, r)
im = bpy.data.images.new("测试图", 60, 40, float_buffer=True, alpha=True)
data = np.zeros((40, 60, 4), np.float32)
data[:, :30, 0] = 1
data[:, 30:, 1] = 1
data[19:21, 13:15, :3] = (0, 0, 1)
data[:, :, 3] = 1
im.pixels.foreach_set(data.ravel())
im.update()
r = engine.create(s, "IMAGE", size=(6, 4), image=im)
a = render()
fx = catalog.apply(s, r, "E09.14")
fx.inputs["采样点"].default_value = (-1.0, 0, 0)
check([1, 0, 0])
fx.inputs["采样点"].default_value = (1.0, 0, 0)
check([0, 1, 0])
remove()
for code in ("E13.04", "E13.05"):
    n = catalog.apply(s, r, code)
    n.inputs["半径"].default_value = 3
    b = render()
    assert b[:, :, 2].sum() < a[:, :, 2].sum() * 0.5
    remove()
print("PHOTO PASS", flush=True)
ba.unregister()
