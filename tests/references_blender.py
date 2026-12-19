"""A second layer can supply a raw source, a mask, or animated effects + masks."""

import os
import sys
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import animation, catalog, deform, engine, materials, references
from blender_ae.dialogs import finish

WORK = Path(os.environ.get("BAE_TEST_DIR", ROOT / ".work"))
ba.register()
s = engine.new_scene(width=100, height=60, duration=50)
c = bpy.context
c.window.scene = s
s.eevee.taa_render_samples = 2
s.render.dither_intensity = 0
s.render.filepath = str(WORK / "ref.png")
s.render.film_transparent = True
s.render.image_settings.color_mode = "RGBA"
s.view_settings.view_transform = "Raw"
source = engine.create(s, "SOLID", "遮罩源", color=(0.4, 0.72, 0.05, 1)).name
target = engine.create(s, "SOLID", "前景", color=(0.83, 0.14, 0.24, 1)).name


def render(t=0):
    s.frame_set(t)
    bpy.ops.render.render(write_still=True)
    pic = bpy.data.images.load(s.render.filepath, check_existing=False)
    pic.colorspace_settings.name = "Non-Color"
    data = np.array(pic.pixels[:]).reshape(60, 100, 4)
    bpy.data.images.remove(pic)
    assert np.isfinite(data).all()
    return data[[30, 30], [25, 75], :]


def props(fx):
    return {ch.label: (tag, ch) for tag, ch in references.controls(s.bae.layers[target].obj, fx)}


def rgba(t, expect):
    data = render(t)
    print(t, "samples", data.round(3), flush=True)
    assert np.allclose(data, expect, atol=0.025), (data, expect)


r = s.bae.layers[source]
r.obj.location = (15, 5, 3)
r.obj.scale = (0.3, 0.3, 1)
deform.mask(r, [(-4, -2.5), (0, -2.5), (0, 2.5), (-4, 2.5)])
n = catalog.apply(s, r, "E09.15")
tint = next(ch for tag, ch in materials.fx_controls(n) if ch.is_color)
for time, v in [(0, 0.12), (24, 0.90)]:
    tint.set(0, v)
    tint.insert(time, 0)
r = s.bae.layers[target]
obj = r.obj
fx = catalog.apply(s, r, "E04.10")
tag, ch = props(fx)["从图层获取遮罩"]
assert animation.resolve(r, tag).choices == ("本图层", "遮罩源")
fx.inputs["用于遮罩"].default_value = 1
ch.set(0, 2)
finish(c, sync=False)
assert references.uid(fx, 0) == source
assert not s.compositor_effects[:]
out = render()
print("raw", out.round(2), flush=True)
assert np.allclose(out[:, 3], 0.4, atol=0.03)
fx.inputs["用于遮罩"].default_value = 4
kind = props(fx)["从图层获取遮罩 · 输入"][1]
kind.set(0, 2)
out = render()
print("mask", out.round(2), flush=True)
assert np.allclose(out[:, 3], [1, 0], atol=0.03)
kind.set(0, 3)
fx.inputs["用于遮罩"].default_value = 1
fx.inputs["预乘遮罩图层"].default_value = True
# Red values can extend beyond alpha. The alpha input must still match the mask.
assert abs(render(0)[0, 3] - 0.12) < 0.025
assert abs(render(12)[0, 3] - 0.51) < 0.025
assert abs(render(24)[0, 3] - 0.9) < 0.025
fx.inputs["用于遮罩"].default_value = 4
assert np.allclose(render(24)[:, 3], [1, 0], atol=0.03)
other = catalog.apply(s, s.bae.layers[source], "E04.01")
try:
    references.choose(s, s.bae.layers[source].obj, other, 0, target, 3)
    raise AssertionError("Cyclic reference")
except ValueError:
    pass
materials.change(s.bae.layers[source].obj, other["bae_fx"], "delete")
materials.change(obj, fx["bae_fx"], "delete")
fx = catalog.apply(s, r, "E04.01")
references.choose(s, obj, fx, 0, source, 1)
rgba(0, [0.615, 0.43, 0.145, 1])
fx.inputs["与原始图像混合"].default_value = 100
rgba(0, [0.83, 0.14, 0.24, 1])
fx.inputs["与原始图像混合"].default_value = 0
rgba(0, [0.4, 0.72, 0.05, 1])
materials.change(obj, fx["bae_fx"], "delete")
fx = catalog.apply(s, r, "E04.09")
references.choose(s, obj, fx, 0, source, 1)
references.choose(s, obj, fx, 1, source, 1)
fx.inputs["将源 1 设置为红色"].default_value = 2
fx.inputs["将源 2 设置为绿色"].default_value = 1
rgba(0, [0.72, 0.4, 0.24, 1])
s.bae.layers.move(0, 1)
assert references.uid(fx, 0) == source
rgba(0, [0.72, 0.4, 0.24, 1])
s.bae.layers[source].obj.color[1] = 0.03
rgba(0, [0.03, 0.4, 0.24, 1])
file = WORK / "reference.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(file))
bpy.ops.wm.open_mainfile(filepath=str(file))
s = c.scene
rgba(0, [0.03, 0.4, 0.24, 1])
fx = materials.effects(s.bae.layers[target].obj)[0]
assert references.uid(fx, 0) == source
engine.delete(s, s.bae.layers[source])
assert references.uid(fx, 0) == references.LOCAL
rgba(0, [0.14, 0.83, 0.24, 1])
print("REFERENCES PASS", flush=True)
ba.unregister()
