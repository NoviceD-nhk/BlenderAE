"""Sample EEVEE output through color effects, order changes, alpha and masks."""

import sys
from os import environ
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import catalog, deform, engine, materials

ba.register()
s = engine.new_scene(width=96, height=96, duration=90)
bpy.context.window.scene = s
s.eevee.taa_render_samples = 3
s.render.dither_intensity = 0
s.render.filepath = str(Path(environ.get("BAE_TEST_DIR", str(ROOT / ".work"))) / "pixels.png")


def render(frame=0):
    s.frame_set(frame)
    bpy.ops.render.render(write_still=True, scene=s.name)
    img = bpy.data.images.load(s.render.filepath, check_existing=False)
    out = np.array(img.pixels[:]).reshape(96, 96, 4)
    bpy.data.images.remove(img)
    assert np.isfinite(out).all()
    return out


r = engine.create(s, "SOLID", color=(0.15, 0.15, 0.15, 1))
ramp = catalog.apply(s, r, "E09.17")
for label, val in {
    "起点 X": 0,
    "起点 Y": 0.5,
    "终点 X": 1,
    "终点 Y": 0.5,
    "起始颜色": (0.25, 0, 0, 1),
    "结束颜色": (0, 0.25, 0, 1),
}.items():
    ramp.inputs[label].default_value = val
img = render()
print("RAMP", img[47, 8], img[47, 88], flush=True)
assert img[47, 8, 0] > 0.46 and img[47, 8, 1] < 0.2
assert img[47, 88, 1] > 0.46 and img[47, 88, 0] < 0.2
exposure = catalog.apply(s, r, "E06.20")
exposure.inputs["曝光度"].default_value = 2
bright = render()
assert bright[47, 8, 0] > 0.89
materials.change(r.obj, exposure["bae_fx"], "up")
assert abs(render()[47, 8, 0] - img[47, 8, 0]) < 0.03
mask = deform.mask(r, [(-5, -5), (5, -5), (5, 1.5), (-5, 1.5)])
wipe = catalog.apply(s, r, "E20.14")
edge = render()
print("MASK", edge[22, 13], edge[22, 81], edge[80, 81], flush=True)
assert edge[22, 13, 3] < 0.02 and edge[22, 81, 3] > 0.95 and edge[80, 81, 3] < 0.02
materials.change(r.obj, wipe["bae_fx"], "toggle")
assert render()[22, 13, 3] > 0.98
materials.change(r.obj, wipe["bae_fx"], "delete")
assert materials.tree_for(r.obj).nodes["BA.MaskBlend"].inputs[0].links[0].from_node.name == "BA.Info"
deform.remove(r, "PEN")
assert render()[80, 81, 3] > 0.98
trans = catalog.apply(s, r, "P35.22")
assert render(0)[43, 34, 3] < 0.02
mid = render(12)
assert mid[25, 8, 3] > 0.94 and mid[25, 81, 3] < 0.04
assert render(33)[43, 34, 3] > 0.95
materials.change(r.obj, trans["bae_fx"], "delete")
mirror = catalog.apply(s, r, "E07.22")
mirrored = render()
assert np.allclose(mirrored[36, 12], mirrored[36, 83], atol=0.02)
assert all(not materials.edited(n) for n in materials.effects(r.obj))
materials.change(r.obj, mirror["bae_fx"], "up")
assert np.allclose(render()[36, 83], img[36, 83], atol=0.02)
materials.change(r.obj, mirror["bae_fx"], "down")
assert np.allclose(render()[36, 83], img[36, 12], atol=0.02)
materials.change(r.obj, mirror["bae_fx"], "delete")
assert np.allclose(render()[36, 83], img[36, 83], atol=0.02)
noise = catalog.apply(s, r, "E13.02")
orig = render()
mirror = catalog.apply(s, r, "E07.22")
mirrored = render()


def error(x, y):
    return abs(x[8:-8, 8:-8, 0] - y[8:-8, 8:-8, 0]).mean()


print(
    "NOISE",
    error(orig, orig[:, ::-1]),
    error(mirrored, mirrored[:, ::-1]),
    error(orig, mirrored),
    orig[:, :, :3].std(),
    flush=True,
)
baseline = error(orig, orig[:, ::-1])
assert baseline > 0.02
assert error(mirrored, mirrored[:, ::-1]) < 0.12 * baseline
# The left half stays put and the right half is replaced by its reflection.
assert np.allclose(error(orig, mirrored), baseline * 0.5, atol=0.002)
assert np.allclose(orig[12:80, 8:43, 0], mirrored[12:80, 8:43, 0], atol=0.012)
materials.change(r.obj, mirror["bae_fx"], "up")
assert error(orig, render()) < 0.006
print("LOOKS PASS", flush=True)
ba.unregister()
