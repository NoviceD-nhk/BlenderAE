import sys
from os import environ
from pathlib import Path

import bpy
import numpy as np

WORK = Path(environ.get("BAE_TEST_DIR", str(Path(__file__).resolve().parents[1] / ".work")))
WORK.mkdir(exist_ok=True, parents=True)

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import blender_ae
from blender_ae import animation, deform, engine

blender_ae.register()
s = engine.new_scene(width=128, height=128, duration=120)
C = bpy.context
C.window.scene = s
s.eevee.taa_render_samples = 2
r = engine.create(s, "SOLID", size=(6, 6), color=(1, 1, 1, 1))
rid = r.name
deform.mask(r, [(-1.0, -1), (1.0, -1), (1.0, 1), (-1.0, 1)])


def render():
    s.render.filepath = str(WORK / "masked.png")
    bpy.ops.render.render(write_still=True, scene=s.name)
    im = bpy.data.images.load(s.render.filepath, check_existing=False)
    pix = np.asarray(im.pixels[:]).reshape((128, 128, 4))
    bpy.data.images.remove(im)
    print("mask pixels", pix[64, 64, 3], pix[64, 86, 3], flush=True)
    return pix[64, 64, 3], pix[64, 86, 3]


inner, outer = render()
assert inner > 0.85 and outer < 0.15
animation.channels(r)["mask:inv"].set(0, 1)
inner, outer = render()
assert inner < 0.15 and outer > 0.85
print("MASK PASS")
p1 = deform.add_pin(r, (-1.0, 0), 0)
ch = animation.channels(r)[p1]
ch.set(1, 1.0)
ch.insert(30)
p2 = deform.add_pin(r, (1.0, 0), 0)
s.frame_set(15)
ch = animation.channels(r)[p1]
print("pins", ch.values(), ch.times(), animation.channels(r)[p2].values(), flush=True)
assert abs(ch.values()[1] - 0.5) < 0.001
mesh = r.obj.evaluated_get(C.evaluated_depsgraph_get()).data
print("subdivided", len(mesh.vertices), flush=True)
assert len(mesh.vertices) > 900
v = [v.co.copy() for v in mesh.vertices]
assert max(co.y for co in v) > 3.01
clone = engine.duplicate(s, r)
assert deform.pin_modifier(clone.obj).node_group != deform.pin_modifier(s.bae.layers[rid].obj).node_group
deform.remove(clone, "PEN")
deform.remove(clone, "PIN")
assert not deform.pin_modifier(clone.obj)
print("DEFORM PASS")
blender_ae.unregister()
