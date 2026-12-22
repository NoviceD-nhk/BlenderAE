# SPDX-License-Identifier: GPL-3.0-or-later
"""Two independent clocks sample the same object Action after scrubs and reload."""
import os
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_ae
from blender_ae import engine, animation, commands, instances, model, sequences
from blender_ae.timing import Span

blender_ae.register()
ctx = bpy.context
s = engine.new_scene(duration=200, fps=24)
ctx.window.scene = s
p = s.bae
arm = engine.create(s, "CUBE", "Arm", first=10, duration=60).obj
for t in (10, 69):
    arm.location.x = t - 10
    arm.keyframe_insert(data_path="location", index=0, frame=t)
curve = animation.bag(arm).fcurves[0]
for key in curve.keyframe_points:
    key.interpolation = "LINEAR"
curve.update()
group = sequences.nest(s, "Puppet")
src = group.name
assert commands._run(ctx, ("duplicate",)) == commands.OK
a = p.focus
assert p.layers[a].kind == "INSTANCE"
engine.change_span(s, p.layers[a], Span.read(p.layers[a]).shift(20))
p.layers[a].obj.location.y = 7
b = instances.duplicate(s, p.layers[src]).name
engine.change_span(s, p.layers[b], Span.read(p.layers[b]).retime(200))
engine.remap(s, p.layers[a])
ch = animation.channels(p.layers[a])["M"]
for t, value in ((30, 50), (50, 10), (70, 10), (90, 30)):
    ch.set(0, value/24)
    ch.insert(t)
instances.sync(s, p.layers[a])


def verify():
    first, second = [p.layers[k].instance_group.objects[0] for k in (a,b)]
    for o in (first,second):
        assert o.animation_data.nla_tracks[0].strips[0].action == arm.animation_data.action
    for frame, x in ((30,50), (50,10), (40,30), (66,10), (80,20), (30,50)):
        s.frame_set(frame)
        assert not first.hide_render and not first.hide_viewport, frame
        assert abs(first.location.x - x) < .001, (frame, first.location.x, x)
        assert abs(first.matrix_world.translation.y - 7) < .001
        assert abs(second.location.x - (frame-10)/2) < .001, (frame, second.location.x)
    for frame in (29, 90):
        s.frame_set(frame)
        assert first.hide_render and first.hide_viewport and not second.hide_render, frame


verify()
path = os.path.join(os.environ["BAE_TEST_DIR"], "instances.blend")
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
s = ctx.scene
p = s.bae
arm = s.objects["Arm"]
verify()
# An AE timeline edit isolates the active action. Both players must follow it.
model.select(s, p.layers[src], sync=False)
sequences.navigate(s, p.layers[src])
channel = animation.channels(next(r for r in p.layers if r.obj == arm))["P"]
channel.set(0, 9)
channel.insert(20, 0)
from blender_ae import dialogs
dialogs.finish(ctx)
s.frame_set(50)
assert abs(p.layers[a].instance_group.objects[0].location.x - 9) < .001
s.frame_set(30)
assert abs(p.layers[b].instance_group.objects[0].location.x - 9) < .001
sequences.navigate(s)
engine.delete(s, p.layers[a])
engine.delete(s, p.layers[b])
assert arm.name in s.objects and not any(o.get("bae_link") for o in s.objects)
print("INSTANCES PASS")
