import sys
from os import environ
from pathlib import Path

import bpy
import numpy as np

WORK = Path(environ.get("BAE_TEST_DIR", str(Path(__file__).resolve().parents[1] / ".work")))
WORK.mkdir(exist_ok=True, parents=True)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import blending, engine
from blender_ae.timing import Span

ba.register()
s = engine.new_scene(width=128, height=128)
c = bpy.context
c.window.scene = s
s.eevee.taa_render_samples = 4
s.render.dither_intensity = 0


def take():
    s.render.filepath = str(WORK / "blend.png")
    bpy.ops.render.render(write_still=True, scene=s.name)
    im = bpy.data.images.load(s.render.filepath, check_existing=False)
    pix = np.array(im.pixels[:]).reshape(128, 128, 4)
    bpy.data.images.remove(im)
    return np.power((pix[:, :, :3] + 0.055) / 1.055, 2.4)


bg = engine.create(s, "SOLID", color=(0.2, 0.4, 0.6, 1))
bg.obj.location.z = -1.3
fg = engine.create(s, "SOLID", color=(0.5, 0.25, 0.1, 1))
for mode, expected in [
    ("NORMAL", [0.5, 0.25, 0.1]),
    ("MULTIPLY", [0.1, 0.1, 0.06]),
    ("SCREEN", [0.6, 0.55, 0.64]),
    ("ADD", [0.7, 0.65, 0.7]),
]:
    blending.set_blend(fg.obj, mode)
    fg.blend = mode
    pixel = take()[64, 64]
    print(mode, pixel, flush=True)
    assert np.allclose(pixel, expected, atol=0.016), (mode, pixel)
engine.delete(s, fg)
engine.create(s, "LIGHT")
cube = engine.create(s, "CUBE", color=(1, 0.04, 0.01, 1))
cid = cube.name
src = engine.create(s, "ELLIPSE", size=(0.82, 0.82))
src.obj.location.z = 2.3
srcid = src.name
cube = s.bae.layers[cid]
base = take()[64, 73]
blending.set_matte(s, cube, src, "ALPHA_INV")
s.frame_set(0)
result = take()
print("CENTER,BORDER", result[64, 64], result[64, 73], base, flush=True)
assert np.allclose(result[64, 64], [0.2, 0.4, 0.6], atol=0.025)
assert np.allclose(result[64, 73], base, atol=0.035)
assert len(cube.obj.data.vertices) == 8
src.obj.location.x = 0.5
result = take()
print("MOVED", result[64, 64], result[64, 73], flush=True)
assert np.allclose(result[64, 73], [0.2, 0.4, 0.6], atol=0.025)
assert result[64, 64, 0] > 0.45
engine.change_span(s, src, Span.read(src).trim("in", 10))
s.frame_set(0)
assert np.allclose(take()[64, 73], base, atol=0.035)
s.frame_set(10)
assert np.allclose(take()[64, 73], [0.2, 0.4, 0.6], atol=0.025)
blending.remove_matte(cube)
blending.set_blend(cube.obj, "SCREEN")
cube.blend = "SCREEN"
result = take()
print("CUBE SCREEN", result[64, 64], flush=True)
assert all(result[64, 64] >= [0.19, 0.38, 0.58])
print("BLEND PASS")
ba.unregister()
