import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_ae
from blender_ae import animation, engine, materials, physics

blender_ae.register()
s = engine.new_scene()
bpy.context.window.scene = s
for key in physics.FIELDS:
    r = engine.create(s, key)
    assert r.obj.field.type == key
    ch = animation.channels(r)["T"]
    ch.insert(0)
    ch.set(0, 4)
    ch.insert(22)
    assert ch.times() == [0, 22]
    engine.delete(s, r)
r = engine.create(s, "CUBE")
s.frame_set(0)
materials.add(r.obj, "RIGID")
assert r.obj.rigid_body.type == "ACTIVE"
ch = animation.resolve(r, "rig:mass")
ch.set(0, 2)
ch.insert(10)
assert abs(r.obj.rigid_body.mass - 2) < 1e-5
uid = r.name
copy = engine.duplicate(s, r)
assert copy.obj.name in s.rigidbody_world.collection.objects
copy_name = copy.obj.name
engine.delete(s, copy)
assert copy_name not in bpy.data.objects
assert copy_name not in s.rigidbody_world.collection.objects
r = s.bae.layers[uid]
materials.change(r.obj, "rig", "delete")
assert not r.obj.rigid_body
r = engine.create(s, "RECT")
m = materials.add(r.obj, "CLOTH")
assert m.type == "CLOTH" and m.settings
assert len(list(materials.mod_controls(m))) == 3
print("PHYSICS PASS")
blender_ae.unregister()
