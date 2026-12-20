# SPDX-License-Identifier: GPL-3.0-or-later
"""A project source survives the last layer and is shared across comps."""

import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe

from blender_ae import animation, compositions, engine, materials, model, project

p = FrameProbe("project", 96, 64)
s = p.scene
s.render.fps = 12


def remove(scene):
    for uid in [x.name for x in scene.bae.layers if x.kind != "CAMERA"]:
        engine.delete(scene, scene.bae.layers[uid])


movie = engine.load(s, str(next(WORK.glob("testmovie*.mp4"))), 0)
clip = movie.asset_id
print("movie", clip, project.find(clip).seconds)
assert clip and not movie.sound and abs(project.find(clip).seconds - 0.5) < 1.0e-5
engine.create(s, "SOLID", "底色", color=(0.1, 0.2, 0.3, 1), size=(2, 2))
solid = model.active(s).asset_id
assert project.find(solid).folder
source = engine.load(s, str(WORK / "分层.psd"), 0)
assert source.kind == "PSD"
hand = source.asset_id
assert hand and project.find(hand).image.packed_file
assert project.find(project.find(hand).folder).label == "分层.psd"
effects = materials.add(source.obj, "INVERT")
ch = animation.channels(source)["P"]
ch.insert(0)
ch.set(0, 4)
ch.insert(10)
layer = engine.load(s, WORK / "time-original.wav", 0)
wave = layer.asset_id
assert project.find(wave).sound
assert len(list(project.uses(project.items()[clip]))) == 1
remove(s)
assert not list(project.uses(project.items()[hand]))
assert len(list(project.assets())) == 7
save = str(WORK / "assets.blend")
bpy.ops.wm.save_as_mainfile(filepath=save)
bpy.ops.wm.open_mainfile(filepath=save)
s = p.scene = bpy.context.scene
ids = project.place(s, (hand, solid, clip, wave), 3)
assert [r.name for r in s.bae.layers[:4]] == ids
assert [r.name for r in model.selection(s)] == ids
h, a, b, d = s.bae.layers[:4]
assert list(h.obj.location) == [0, 0, 0] and not animation.channels(h)["P"].times()
assert (
    not materials.effects(h.obj)
    and h.obj.active_material.node_tree.nodes["BA.Image"].image == project.find(hand).image
)
assert h.obj["bae_psd_rect"][:] == project.find(hand).rect[:]
assert a.asset_id == solid and np.allclose(a.obj.color, (0.1, 0.2, 0.3, 1))
assert b.first == 3 and b.end == 9
assert d.first == 3 and d.end == 27 and engine.sound_strip(s, d).sound == project.find(wave).sound
print("media and audio restored", flush=True)
remove(s)
# Folders affect the project listing only. Reject accidental recursive moves.
u = project.folder(s, "海报").name
v = project.folder(s, "插画", parent=u).name
project.organize(s, [solid, hand], v)
try:
    project.organize(s, [u], v)
except ValueError:
    pass
else:
    raise AssertionError("recursive folders")
s.bae.folded = "bin:" + u
assert all(x.uid != hand for x, level in project.tree(s, project.items()))
s.bae.project_filter = "手掌"
assert [(x.uid, level) for x, level in project.tree(s, project.items())] == [(hand, 0)]
s.bae.project_filter = ""
s.bae.folded = ""
project.place(s, [u], 0)
assert len(s.bae.layers) == 3
remove(s)
project.place(s, [clip], 0)
base = p.render(3)
row = compositions.nest(s, "片头")
child = row.source
ck = project.scene_key(child)
remove(s)
assert ck in project.items()
uid = project.place(s, [ck], 1)[0]
result = p.render(4)
print("from shot", np.mean(abs(result - base)), flush=True)
assert np.mean(abs(result - base)) < 0.003
other = engine.new_scene("竖版", width=96, height=128, fps=24, duration=96)
other.eevee.taa_render_samples = 3
other.view_settings.view_transform = "Raw"
uid2 = project.place(other, [ck], 2)[0]
r2 = other.bae.layers[uid2]
assert r2.source == child and r2.first == 2 and r2.end == 14
assert r2.obj != s.bae.layers[uid].obj
for target in (s, other, child):
    try:
        project.place(child, [wave, project.scene_key(target)])
    except ValueError:
        pass
    else:
        raise AssertionError(target.name)
assert len(child.bae.layers) == 1
print("acyclic ok", flush=True)
# Opening an inner composition via project must update both parents.
compositions.enter(bpy.context, s.bae.layers[uid])
target = child.bae.layers[0]
fx = materials.add(target.obj, "INVERT")
compositions.back(bpy.context)
after = p.render(4)
print("edit", base[32, 48], after[32, 48], flush=True)
assert np.max(abs(after[32, 48, :3] - (1 - base[32, 48, :3]))) < 0.025
assert bpy.context.scene == s
assert len(list(project.uses(project.items()[ck]))) == 2
remove(s)
project.place(s, [clip, clip], 0)
assert len([r for r in s.bae.layers if r.asset_id == clip]) == 1
project.place(s, [clip], 1)
assert len([r for r in s.bae.layers if r.asset_id == clip]) == 2
assert len([x for x in project.assets() if x.kind == "MOVIE"]) == 1
# Alt-drag retains layer identity, effects, masks, and keyframes.
target = model.active(s)
uid = target.name
target.locked = True
try:
    project.replace(s, [hand], uid)
except ValueError:
    pass
else:
    raise AssertionError("locked replace")
target.locked = False
model.select(s, target)
fx = materials.add(target.obj, "INVERT")
ch = animation.channels(target)["P"]
ch.insert(0)
ch.set(0, 0.2)
ch.insert(6)
project.replace(s, [hand], uid)
assert (
    target.kind == "PSD"
    and target.asset_id == hand
    and target.original_layer_id == project.find(hand).psd_id
)
assert len(materials.effects(target.obj)) == 1 and animation.channels(target)["P"].times() == [0, 6]
project.replace(s, [clip], uid)
assert target.kind == "MOVIE" and target.end == 7 and not target.original_layer_id
assert target.obj.active_material.node_tree.nodes["BA.Image"].image == project.find(clip).image
assert len(materials.effects(target.obj)) == 1
project.remove([u, v])
assert not project.find(u) and not project.find(v) and not project.find(hand).folder
assert not project.find(solid).folder
project.remove([hand])
assert not project.find(hand) and (WORK / "分层.psd").exists()
remove(s)
a = project.find(wave)
a.frame_in, a.frame_out = 4, 10
new = project.place(s, [wave], 8)[0]
r = s.bae.layers[new]
sound = engine.sound_strip(s, r)
print("sound", a.fps, r.first, r.end, r.origin, sound.left_handle, sound.right_handle, flush=True)
assert r.first == 8 and r.end == 14 and sound.left_handle == 8 and sound.right_handle == 14
project.replace(s, [wave], new)
assert len(s.sequence_editor.strips) == 1 and engine.sound_strip(s, r).sound == a.sound
project.remove([wave])
assert new not in s.bae.layers and (WORK / "time-original.wav").exists()
p.finish("project")
