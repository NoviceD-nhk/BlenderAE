# SPDX-License-Identifier: GPL-3.0-or-later
import os
from pathlib import Path
import sys
import bpy

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import blender_ae
from blender_ae import animation, beacon_demo, sequences

blender_ae.register()
work = Path(os.environ["BAE_TEST_DIR"])
s = beacon_demo.create()
bpy.context.window.scene = s
for other in list(bpy.data.scenes):
    if other != s:
        bpy.data.scenes.remove(other)
assert not any(o.parent or o.constraints for o in s.objects)
assert len(sequences.shots(s)) == 1
channels = animation.channels(sequences.shots(s)[0])
assert channels["P"].times() == channels["R"].times() == [0,70,143]
bpy.ops.wm.save_as_mainfile(filepath=str(work / "Beacon.blend"), compress=True)
s.render.resolution_percentage = 45
s.eevee.taa_render_samples = 8
for t in (0,68,143):
    s.frame_set(t)
    s.render.filepath = str(work / f"beacon-{t}.png")
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(s.render.filepath)
    assert img.pixels[4*(img.size[1]//2*img.size[0]+img.size[0]//2)+3] > .95

# Reproduce Settings on the original six-second composition. The entire
# scene used to follow the new end, even though the camera keys stayed put.
def spans():
    return {r.name: (r.first, r.end, r.origin, r.stretch) for r in s.bae.layers}


original = spans()
for duration, options in ((240, {}), (96, {"extend": True}), (240, {"extend": True})):
    assert bpy.ops.bae.dialog(kind="settings", duration=duration, fps=24, **options) == {"FINISHED"}
    assert s.frame_end == duration - 1 and spans() == original
    assert channels["P"].times() == channels["R"].times() == [0, 70, 143]
    if duration > 144:
        assert sequences.cuts(s)[-1] == (144, duration, None)

s.frame_set(144)
s.render.filepath = str(work / "beacon-144.png")
bpy.ops.render.render(write_still=True)
tail = bpy.data.images.load(s.render.filepath)
assert max(tail.pixels[:][3::4]) == 0, "The extended composition still renders shot 01"
bpy.ops.wm.save_as_mainfile(filepath=str(work / "Beacon-240.blend"), compress=True)
bpy.ops.wm.open_mainfile(filepath=str(work / "Beacon-240.blend"), use_scripts=False)
s = bpy.context.scene
assert s.frame_end == 239 and spans() == original
assert sequences.cuts(s)[-1] == (144, 240, None)
print("BEACON PASS")
