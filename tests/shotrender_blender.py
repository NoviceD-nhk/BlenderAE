# SPDX-License-Identifier: GPL-3.0-or-later
"""Check actual camera cuts in EEVEE output and export an editable test scene."""
import os
import sys
from pathlib import Path
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_ae
from blender_ae import shot_demo, sequences

blender_ae.register()
work = Path(os.environ["BAE_TEST_DIR"])
s = shot_demo.create()
bpy.context.window.scene = s
for other in list(bpy.data.scenes):
    if other != s:
        bpy.data.scenes.remove(other)
assert len(s.view_layers) == 1 and not s.get("bae_stack_id")
assert len(s.timeline_markers) == 3
bpy.ops.wm.save_as_mainfile(filepath=str(work / "Orbit.blend"), compress=True)
s.render.resolution_percentage = 40
s.eevee.taa_render_samples = 4
for t in (48, 60, 120, 59, 119):
    s.frame_set(t)
    assert s.camera == sequences.shots(s)[t//60].shot_camera
    s.render.filepath = str(work / f"{t}.png")
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(s.render.filepath)
    w, h = image.size
    idx = (int(.95*h)*w + int(.06*w))*4
    r, g, b, a = image.pixels[idx:idx+4]
    assert a > .95 and (r > g > b, g > b > r, b > g > r)[t//60], (t,r,g,b,a)
duet = shot_demo.duet()
bpy.context.window.scene = duet
bpy.data.scenes.remove(s)
assert len([r for r in duet.bae.layers if r.instance_group]) == 2
bpy.ops.wm.save_as_mainfile(filepath=str(work / "Duet.blend"), compress=True)
duet.render.resolution_percentage = 50
duet.eevee.taa_render_samples = 4
for t in (20, 54, 99):
    duet.frame_set(t)
    duet.render.filepath = str(work / f"Duet-{t}.png")
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(duet.render.filepath)
    w, h = image.size
    for x in (.262, .738):
        idx = (int(.43*h)*w + int(x*w))*4
        r, g, b, a = image.pixels[idx:idx+4]
        assert r > .85 and g < .45 and b < .4, (t, x, r, g, b, a)
print("SHOTRENDER PASS")
