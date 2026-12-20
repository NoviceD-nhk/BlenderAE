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
    return pix[:, :, 3]


alpha = render()
inner, outer = alpha[64, 64], alpha[64, 86]
assert inner > 0.85 and outer < 0.15
animation.channels(r)["mask:inv"].set(0, 1)
alpha = render()
inner, outer = alpha[64, 64], alpha[64, 86]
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
# Removing two non-adjacent sockets keeps the original pin data paths and keys.
extra = [deform.add_pin(clone, (x, 1), 0) for x in (-0.7, 0, 0.7)]
tip = dict(deform.pin_channels(clone.obj))[extra[-1]]
tip.set(1, 1.5)
tip.insert(30)
tip_path = tip.path
assert deform.remove_pins(clone, [p2, extra[1]])
pins = dict(deform.pin_channels(clone.obj))
assert list(pins) == [p1, extra[0], extra[-1]]
assert [c.label for c in pins.values()] == ["图钉 1", "图钉 2", "图钉 3"]
assert pins[extra[-1]].path == tip_path and pins[extra[-1]].times() == [0, 30]
assert pins[p1].times() == [0, 30]
assert list(dict(deform.pin_channels(s.bae.layers[rid].obj))) == [p1, p2]
s.frame_set(15)
assert abs(pins[extra[-1]].values()[1] - 1.25) < 0.001
assert abs(pins[p1].values()[1] - 0.5) < 0.001
assert not deform.remove_pins(clone, [p2])
assert deform.add_pin(clone, (1, 0), 15) not in {*extra, p1, p2}
deform.remove(clone, "PEN")
deform.remove(clone, "PIN")
assert not deform.pin_modifier(clone.obj)
engine.delete(s, clone)
engine.delete(s, s.bae.layers[rid])
curve = engine.create(s, "SOLID", size=(6, 6), color=(1, 1, 1, 1))
points = [(0, -2), (2, 0), (0, 2), (-2, 0)]
a = 1.1045695
deform.mask(curve, points, [(a, 0), (0, a), (-a, 0), (0, -a)])
hand = animation.channels(curve)["mask:handle:0"]
hand.insert(0)
hand.set(0, 0.5)
hand.insert(12)
s.frame_set(0)
alpha = render()
assert alpha[79, 79] > 0.85 and alpha[86, 86] < 0.15 and alpha[64, 64] > 0.85
assert abs(hand.values()[0] - a) < 0.0001
s.frame_set(6)
assert abs(hand.values()[0] - (a + 0.5) / 2) < 0.0001
print("BEZIER PASS")
print("DEFORM PASS")
blender_ae.unregister()
