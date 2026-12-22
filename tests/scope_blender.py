# SPDX-License-Identifier: GPL-3.0-or-later
"""Render scoped compositor changes across cuts, overlap, reload and reassignment."""
import os
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_ae
from blender_ae import commands, engine, model, postprocess as post, sequences as seq
from blender_ae.timing import timeline_bounds, timeline_offset, Span

blender_ae.register()
ctx = bpy.context
work = Path(os.environ["BAE_TEST_DIR"])
s = engine.new_scene(duration=180, fps=24)
ctx.window.scene = s
s.render.resolution_x = 96
s.render.resolution_y = 54
s.eevee.taa_render_samples = 2
s.render.image_settings.file_format = "OPEN_EXR"
p = s.bae
p.zoom, p.view_start = 2, 12
s.use_preview_range = True
s.frame_preview_start, s.frame_preview_end = 8, 142
master = post.create(s, "ADJUST", "Master")
a = seq.new_shot(s, "A", 0, 60).name
engine.create(s, "SOLID", "Blue", color=(0, 0, 1, 1))
seq.navigate(s)
assert (p.zoom, p.view_start) == (2, 12)
assert (s.frame_preview_start, s.frame_preview_end) == (8, 142)
b = seq.new_shot(s, "B", 60, 60).name
card = engine.create(s, "SOLID", "Green", color=(0, 1, 0, 1))
assert timeline_bounds(s) == (60, 120) and timeline_offset(s) == 60
assert (s.frame_preview_start, s.frame_preview_end) == (60, 119)
assert not post.local_effects(s)
assert p.zoom == 1 and p.view_start == 60
commands.zoom(ctx, 3)
commands.set_work(s, "in", 65)
old = p.zoom, p.view_start
group = seq.nest(s, "Nested")
engine.change_span(s, group, Span.read(group).trim("in", 74).trim("out", 104))
seq.navigate(s, group)
assert (p.zoom, p.view_start) == (1, 74)
assert timeline_bounds(s) == (74, 104)
assert post.current_shot(s).name == b
red = post.create(s, "SOLID", "Red", (1, 0, 0, 1))
assert red.node_group[post.SHOT] == b
assert post.local_effects(s) == [red]
assert post.effects(s) == [red, master]
seq.navigate(s)
assert (p.zoom, p.view_start) == old
assert (s.frame_preview_start, s.frame_preview_end) == (65, 119)
seq.navigate(s)
assert post.local_effects(s) == [master]
assert (s.frame_preview_start, s.frame_preview_end) == (8, 142)
seq.navigate(s, p.layers[b])
assert (p.zoom, p.view_start) == (1, 60)
assert (s.frame_preview_start, s.frame_preview_end) == (60, 119)
seq.navigate(s)
c = seq.new_shot(s, "C", 120, 60).name
engine.create(s, "SOLID", "Green C", color=(0, 1, 0, 1))
adj = post.create(s, "ADJUST", "C light")
grade = next(n for n in adj.node_group.nodes if n.bl_idname == "CompositorNodeBrightContrast")
grade.inputs["Brightness"].default_value = 35
seq.navigate(s)
assert post.effects(s) == [red, adj, master]


def pixel(t):
    s.frame_set(t)
    path = str(work / f"scope-{t}.exr")
    s.render.filepath = path
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(path, check_existing=False)
    i = 4 * (27 * 96 + 48)
    result = tuple(img.pixels[i:i+4])
    bpy.data.images.remove(img)
    print(t, result, flush=True)
    return result


def check(t, channel):
    rgba = pixel(t)
    assert rgba[channel] > .9 and max(rgba[j] for j in range(3) if j != channel) < .04, (t, rgba)


check(59, 2)
check(60, 0)
check(119, 0)
assert pixel(120)[0] > .1
seq.roll(s, a, b, seq.cut_snapshot(p, a, b), 5)
check(64, 2)
check(65, 0)
seq.ripple(s, p.layers[a], 70)
check(69, 2)
check(70, 0)
engine.change_span(s, p.layers[c], Span.read(p.layers[c]).shift(-10))
assert pixel(116)[0] > .1 and pixel(116)[1] > .9
path = str(work / "scope.blend")
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
s = ctx.scene
p = s.bae
check(70, 0)
check(69, 2)
assert bpy.ops.bae.post_scope(effect_name="Red", shot_id="") == {"FINISHED"}
check(69, 0)
assert bpy.ops.bae.post_scope(effect_name="Red", shot_id=a) == {"FINISHED"}
check(69, 0)
check(95, 1)
seq.dissolve(s, p.layers[a])
check(95, 1)
red = s.compositor_effects.get("Red")
assert post.unassigned(s, red) and red in post.local_effects(s)
assert bpy.ops.bae.post_scope(effect_name="Red", shot_id=b) == {"FINISHED"}
check(95, 0)
print("SCOPE PASS")
