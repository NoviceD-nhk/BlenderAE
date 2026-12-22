# SPDX-License-Identifier: GPL-3.0-or-later
"""The main view must not inherit animation from a shot before or after it."""
import os
import sys
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_ae
from blender_ae import animation, beacon_demo, engine, sequences
from blender_ae.timing import Span

blender_ae.register()
work = Path(os.environ["BAE_TEST_DIR"])
s = beacon_demo.create()
bpy.context.window.scene = s
shot = sequences.shots(s)[0]
cam = shot.shot_camera
assert not s.bae.base_camera
engine.change_span(s, shot, Span.read(shot).trim("out", 40))
s.frame_set(39)
base = s.bae.base_camera
assert base and base != cam and base.data != cam.data
assert not base.animation_data and not base.parent and not base.constraints
# Place a card in the next span while the playhead still shows the lighthouse.
card = engine.create(s, "RECT", "外层素材", first=40, size=(4, 2)).obj
s.frame_set(39)  # Evaluate the visibility drivers just added by engine.create.
assert s.camera == cam and card.hide_render, (s.camera, card.hide_render)
assert not card.parent and card.location.length < .001
count = len(s.objects)
for t in (40, 70, 143, 39, 40, 10, 120):
    s.frame_set(t)
    assert s.camera == (cam if t < 40 else base)
    assert card.hide_render == (t < 40)
    engine.refresh(s)
    assert len(s.objects) == count
    assert s.bae.base_camera == base

s.frame_set(40)
s.render.filepath = "//"
bpy.ops.wm.save_as_mainfile(filepath=str(work / "Beacon-gap.blend"), compress=True)
s.render.resolution_percentage = 25
s.eevee.taa_render_samples = 8


def bounds(frame):
    s.frame_set(frame)
    s.render.filepath = str(work / f"outside-{frame}.png")
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(s.render.filepath)
    width, height = img.size
    pixels = [i for i, alpha in enumerate(img.pixels[:][3::4]) if alpha > .5]
    assert pixels
    xs, ys = [i % width for i in pixels], [i // width for i in pixels]
    return min(xs), max(xs), min(ys), max(ys)


assert bounds(39) == (0, 479, 0, 269)
extents = [bounds(frame) for frame in (40, 70, 143)]
print("Main card bounds", extents, flush=True)
assert all(abs(x-y) <= 1 for box in extents for x, y in zip(box, (144, 335, 87, 182)))
bpy.ops.wm.open_mainfile(filepath=str(work / "Beacon-gap.blend"), use_scripts=False)
s = bpy.context.scene
base = s.bae.base_camera
shot = sequences.shots(s)[0]
cam = shot.shot_camera
assert s.camera == base and base != cam
engine.change_span(s, shot, Span.read(shot).trim("in", 15))
for t in (0, 14, 15, 39, 40):
    s.frame_set(t)
    assert s.camera == (cam if 15 <= t < 40 else base)
shot.enabled = False
engine.refresh(s)
s.frame_set(20)
assert s.camera == base
shot.enabled = True
engine.refresh(s)
assert s.camera == cam
assert animation.channels(shot)["P"].times() == [0, 70, 143]

# Recreate a saved pre-fix file with an invalid trailing marker and a card
# placed using the old camera. Opening it must leave its transforms intact.
engine.change_span(s, shot, Span.read(shot).trim("in", 0))
cam = sequences.shots(s)[0].shot_camera
s.frame_set(40)
s.timeline_markers.get(sequences.PREFIX + "40").camera = cam
s.camera = cam
s.bae.base_camera = None
bpy.data.objects.remove(base, do_unlink=True)
s.frame_set(40)
card = s.objects["外层素材"]
engine.align_plane(s, card)
pose = card.location.copy()
assert pose.length > 1
bpy.ops.wm.save_as_mainfile(filepath=str(work / "legacy-gap.blend"), compress=True)
bpy.ops.wm.open_mainfile(filepath=str(work / "legacy-gap.blend"), use_scripts=False)
s = bpy.context.scene
card = s.objects["外层素材"]
for t in (40, 143):
    s.frame_set(t)
    assert s.camera == s.bae.base_camera and s.camera != sequences.shots(s)[0].shot_camera
    assert (card.location - pose).length < .001
    view = world_to_camera_view(s, s.camera, card.matrix_world.translation)
    assert view.z > 0 and abs(view.x - .5) < .001 and abs(view.y - .5) < .001, view

# A regular precomp with a camera must take over its own part of a gap.
from blender_ae import model
model.select(s, s.bae.layers[card["bae_id"]])
group = sequences.nest(s, "02")
gid = group.name
sequences.navigate(s, group)
local = engine.create(s, "CAMERA").obj
for t, z in ((40, 10), (79, 18)):
    local.location.z = z
    local.keyframe_insert(data_path="location", frame=t)
group = s.bae.layers[gid]
engine.change_span(s, group, Span.read(group).trim("out", 80))
sequences.navigate(s)
base = s.bae.base_camera
for t in (39, 40, 55, 79, 80, 40):
    s.frame_set(t)
    assert s.camera == (sequences.shots(s)[0].shot_camera if t < 40 else local if t < 80 else base)
group.enabled = False
engine.refresh(s)
assert s.camera == base
group.enabled = True
engine.refresh(s)
assert s.camera == local
# Simulate saving the old marker map with the main camera over the whole gap.
s.timeline_markers.get(sequences.PREFIX + "40").camera = base
s.timeline_markers.remove(s.timeline_markers.get(sequences.PREFIX + "80"))
s.camera = base
bpy.ops.wm.save_as_mainfile(filepath=str(work / "precomp-camera.blend"), compress=True)
bpy.ops.wm.open_mainfile(filepath=str(work / "precomp-camera.blend"), use_scripts=False)
s = bpy.context.scene
local = next(r.obj for r in s.bae.layers if r.folder == gid and r.kind == "CAMERA")
assert s.camera == local
s.frame_set(80)
assert s.camera == s.bae.base_camera
s.frame_set(79)
assert s.camera == local and abs(local.location.z - 18) < .001
print("SHOTGAP PASS")
