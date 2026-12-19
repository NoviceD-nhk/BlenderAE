import sys
from os import environ
from pathlib import Path

import bpy

WORK = Path(environ.get("BAE_TEST_DIR", str(Path(__file__).resolve().parents[1] / ".work")))
WORK.mkdir(exist_ok=True, parents=True)

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import blender_ae as ba
from blender_ae import adjustment, animation, engine, materials
from blender_ae.timing import Span

ba.register()
s = engine.new_scene(width=64, height=64, duration=60)
bpy.context.window.scene = s
s.render.dither_intensity = 0
s.eevee.taa_render_samples = 1
layer = engine.create(s, "ADJUST")
uid = layer.name
engine.create(s, "SOLID", color=(0.04, 0.45, 0.7, 1))
layer = s.bae.layers[uid]
assert s.bae.layers[0].name == uid
n = materials.add(layer.obj, "INVERT")


def sample(f):
    s.frame_set(f)
    s.render.filepath = str(WORK / "adjust.png")
    bpy.ops.render.render(write_still=True, scene=s.name)
    img = bpy.data.images.load(s.render.filepath, check_existing=False)
    rgb = img.pixels[8320:8324]
    bpy.data.images.remove(img)
    print("FRAME", f, rgb, flush=True)
    return rgb


engine.change_span(s, layer, Span(10, 30, 0))
a = sample(0)
b = sample(10)
d = sample(30)
assert a[0] < 0.3 and b[0] > 0.9 and d[0] < 0.3, (a, b, d)
ch = animation.channels(layer)["T"]
ch.set(3, 0)
c = sample(15)
assert c[0] < 0.3
ch.set(3, 100)
control = next(materials.fx_controls(n))[1]
control.set(0, 0)
control.insert(10)
control.set(0, 1)
control.insert(20)
assert sample(10)[0] < 0.3
assert sample(20)[0] > 0.9
for key in adjustment.PRESETS:
    if key != "INVERT":
        n = materials.add(layer.obj, key)
        assert n.node_tree
a = sample(18)
print("ADJUST EFFECTS", a, flush=True)
other = engine.duplicate(s, layer)
assert adjustment.tree(other.obj) != adjustment.tree(s.bae.layers[uid].obj)
engine.delete(s, other)
engine.delete(s, s.bae.layers[uid])
assert not s.compositor_effects[:]
print("ADJUST PASS", flush=True)
ba.unregister()
