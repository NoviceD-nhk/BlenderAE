import sys
import os
from pathlib import Path
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_ae
from blender_ae import engine, model, sequences as seq, timeline
from blender_ae.animation import bag
from blender_ae.timing import Span

blender_ae.register()
c = bpy.context
s = engine.new_scene(duration=220)
c.window.scene = s
p = s.bae
base = s.camera
count = len(bpy.data.scenes)
a = seq.new_shot(s, "Intro", 0, 60, spacing=30)
aid, cam1 = a.name, a.shot_camera
obj = engine.create(s, "RECT", "Card").obj
card = p.focus
for t,x in [(10,1),(40,3)]:
    obj.location.x = x
    obj.keyframe_insert(data_path="location", index=0, frame=t)
s.frame_set(10)
before = obj.matrix_world.copy()
model.select_ids(s, [card], sync=False)
g = seq.nest(s, "Cards")
gid = g.name
s.frame_set(10)
assert obj.matrix_world == before
assert p.layers[card].folder == gid and g.folder == aid and obj.name in g.collection.objects
assert [r.kind for _, r in timeline.listing(p)] == ["GROUP", "CAMERA"]
seq.navigate(s, g)
assert [r.obj for _, r in timeline.listing(p)] == [obj]
seq.navigate(s)
seq.navigate(s)
assert not p.scope
b = seq.new_shot(s, "Outro", 60, 60, spacing=30)
bid, cam2 = b.name, b.shot_camera
obj2 = engine.create(s, "RECT", "Next").obj
next_id = p.focus
obj2.keyframe_insert(data_path="location", index=1, frame=62)
seq.navigate(s)
assert len(bpy.data.scenes) == count and not s.get("bae_stack_id") and not s.get("bae_2d_canvas")
s.frame_set(60)
assert round(obj2.matrix_world.translation.x) == 30, obj2.matrix_world


def verify(frame, camera, first, second):
    s.frame_set(frame)
    assert s.camera == camera, (frame, s.camera, camera)
    for ob, show in ((obj, first),(obj2, second)):
        assert bool(ob.hide_render) != show and bool(ob.hide_viewport) != show, (frame, ob, show, ob.hide_render, ob.hide_viewport)


for t in (0, 59, 60, 119, 120, 65, 3):
    verify(t, cam1 if t<60 else cam2 if t<120 else base, t<60, 60<=t<120)
seq.ripple(s,p.layers[aid],75)
verify(74,cam1,True,False)
verify(75,cam2,False,True)
assert p.layers[next_id].first == 75 and p.layers[card].end == 75
assert bag(obj2).fcurves[0].keyframe_points[0].co.x == 77
engine.change_span(s,p.layers[gid],Span.read(p.layers[gid]).shift(4))
assert bag(obj).fcurves[0].keyframe_points[0].co.x == 14
engine.change_span(s,p.layers[gid],Span.read(p.layers[gid]).trim("in",20))
assert bag(obj).fcurves[0].keyframe_points[0].co.x == 14
verify(19,cam1,False,False)
verify(20,cam1,True,False)
snapshot = seq.cut_snapshot(p, gid)
for factor in (101, 102, 103, 70, 42, 100):
    engine.change_span(s, p.layers[gid], snapshot[gid].retime(factor), snapshot=snapshot)
assert Span.read(p.layers[card]) == snapshot[card]
seq.ripple(s, p.layers[aid], 40)
assert Span.read(p.layers[card]) == snapshot[card]
seq.ripple(s, p.layers[aid], 75)
path = os.path.join(os.environ['BAE_TEST_DIR'],'shots.blend')
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
s=c.scene
p=s.bae
cam1,cam2=p.layers[aid].shot_camera,p.layers[bid].shot_camera
obj,obj2=p.layers[card].obj,p.layers[next_id].obj
verify(75,cam2,False,True)
verify(74,cam1,True,False)
seq.dissolve(s,p.layers[bid])
seq.dissolve(s,p.layers[aid])
assert not s.timeline_markers and p.layers[gid].folder == ""
# A native NLA clip must move and scale without rewriting the source Action.
s = engine.new_scene(duration=300)
c.window.scene = s
o = engine.create(s, "CUBE", "NLA").obj
for frame, value in ((0, 0), (40, 4)):
    o.location.x = value
    o.keyframe_insert(data_path="location", index=0, frame=frame)
ad = o.animation_data
action, slot = ad.action, ad.action_slot
ad.action = None
strip = ad.nla_tracks.new().strips.new("Clip", 5, action)
strip.action_slot = slot
root = seq.nest(s, "Motion")
engine.change_span(s, root, Span.read(root).shift(20))
engine.change_span(s, root, Span.read(root).retime(200))
assert strip.frame_start == 30 and strip.frame_end == 110, (strip.frame_start, strip.frame_end)
assert tuple(action.frame_range) == (0,40)
s.frame_set(70)
assert abs(o.location.x - 2) < .001, o.location.x

# An explicit static-layer resize is limited to unlocked root stills that
# covered the old composition, even when a nested group has the same span.
s = engine.new_scene(duration=60)
c.window.scene = s
member = engine.create(s, "RECT", "Member").name
group = seq.nest(s, "Nested").name
still = engine.create(s, "SOLID", "Still").name
late = engine.create(s, "TEXT", "Late", first=10).name
locked = engine.create(s, "RECT", "Locked").name
s.bae.layers[locked].locked = True
keyed = engine.create(s, "RECT", "Animated").name
s.bae.layers[keyed].obj.keyframe_insert(data_path="location", frame=15)
assert bpy.ops.bae.dialog(kind="settings", duration=90) == {"FINISHED"}
assert all(r.end == 60 for r in s.bae.layers)
assert bpy.ops.bae.dialog(kind="settings", duration=60) == {"FINISHED"}
for length in (96, 40):
    assert bpy.ops.bae.dialog(kind="settings", duration=length, extend=True) == {"FINISHED"}
    assert s.bae.layers[still].end == length
    assert all(s.bae.layers[uid].end == 60 for uid in (member, group, late, locked, keyed))
assert bpy.ops.bae.dialog(kind="settings", duration=100) == {"FINISHED"}
assert s.bae.layers[still].end == 40
print("SHOTS PASS")
