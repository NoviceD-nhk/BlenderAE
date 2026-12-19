import sys
from os import environ
from pathlib import Path

import bpy

WORK = Path(environ.get("BAE_TEST_DIR", str(Path(__file__).resolve().parents[1] / ".work")))
WORK.mkdir(exist_ok=True, parents=True)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae as ba
from blender_ae import animation, engine, materials, model
from blender_ae import compositions as comp
from blender_ae.dialogs import finish
from blender_ae.timing import Span

ba.register()
c = bpy.context
s = engine.new_scene(duration=300)
c.window.scene = s
r = engine.create(s, "CUBE", "模型", first=30, duration=120)
id1 = r.name
noise = materials.add(r.obj, "NOISE")
scale = next(ch for _, ch in materials.fx_controls(noise) if ch.label == "缩放")
ch = animation.channels(r)["P"]
for f, x in [(30, 0), (150, 12)]:
    ch.set(0, x)
    ch.insert(f)
    scale.set(0, x + 1)
    scale.insert(f)
s.frame_set(45)
shape = engine.create(s, "ELLIPSE", first=60, duration=30)
model.select(s, s.bae.layers[id1], toggle=True, sync=False)
s.frame_set(60)
a = comp.nest(s, "挥手")
aid = a.name
source = a.source
assert (a.first, a.end) == (30, 150)
assert (source.frame_start, source.frame_end) == (0, 119)
assert animation.channels(source.bae.layers[id1])["P"].times() == [0, 120]
b = engine.duplicate(s, a)
bid = b.name
engine.change_span(s, b, Span.read(b).shift(15).retime(200))


def check(sc, uid, t, x):
    sc.frame_set(t)
    proxies = comp.proxy_objects(sc, uid)
    assert len(proxies) == 2, len(proxies)
    cube = next(o for o in proxies if o["bae_route"] == id1)
    ellipse = next(o for o in proxies if o != cube)
    val = next(
        ch for _, ch in materials.fx_controls(materials.effects(cube)[0]) if ch.label == "缩放"
    ).values()[0]
    print("instance", uid[:4], t, cube.location.x, val, ellipse.hide_render)
    assert abs(cube.location.x - x) < 0.001, (t, cube.location.x, x)
    assert abs(val - x - 1) < 0.001, (val, x)
    assert ellipse.hide_render == (not (3 <= x < 6))


for t, x, y in [(75, 4.5, 1.5), (105, 7.5, 3), (60, 3, 0.75), (90, 6, 2.25)]:
    check(s, aid, t, x)
    check(s, bid, t, y)
comp.enter(c, b)
assert c.scene == source
assert source.frame_current == 22 and abs(source.frame_subframe - 0.5) < 0.01
comp.back(c)
assert c.scene == s and s.frame_current == 90
print("OK shared independent timing and navigation")
b = s.bae.layers[bid]
engine.remap(s, b)
remap = animation.channels(b)["M"]
remap.set(0, 2)
remap.insert(90)
finish(c)
check(s, bid, 90, 6)
check(s, aid, 75, 4.5)
s.frame_set(90)
path = str(WORK / "nested.blend")
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
s = c.scene
check(s, bid, 90, 6)
check(s, aid, 75, 4.5)
engine.delete(s, s.bae.layers[bid])
assert not comp.proxy_objects(s, bid)
check(s, aid, 75, 4.5)
print("NESTING PASS")
ba.unregister()
