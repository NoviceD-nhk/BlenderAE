# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer snapshots independent of the source and the destination scene."""

import sys
import wave
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe

from blender_ae import (
    adjustment,
    animation,
    blending,
    catalog,
    clip_store,
    commands,
    compositions,
    deform,
    engine,
    expressions,
    fx_clip,
    layer_clip,
    markers,
    materials,
    model,
    references,
)
from blender_ae.timing import Span

p = FrameProbe("layers", 96, 64)
s = p.scene
rows = s.bae.layers
card = p.image().name
parent = engine.create(s, "NULL", "手腕").name
plate = engine.create(s, "SOLID", "手掌", color=(0.5, 0.2, 0.9, 1)).name
engine.set_parent(rows[plate], rows[parent])
engine.change_span(s, rows[plate], Span(12, 108, 6, 200))
rows[plate].label = "手掌 · 左"
rows[plate].scale_linked = False
markers.write(s, plate, 24, "合拢", 12)
deform.mask(rows[plate], [(-2, -2), (2, -2), (2, 2), (-2, 2)])
pin = deform.add_pin(rows[plate], (0, 0), 12)
ch = animation.resolve(rows[plate], pin)
ch.set(1, 1)
ch.insert(42)
id0 = catalog.apply(s, rows[parent], "E08.07")["id"]
control = animation.resolve(rows[parent], "ctrl:" + id0)
control.set(0, 30)
expressions.connect(s, rows[plate], "R", 2, rows[parent], id0)
fx = catalog.apply(s, rows[plate], "E04.01")
references.choose(s, rows[plate].obj, fx, 0, card, 3)
fx.label = "自定内容"
blending.set_matte(s, rows[plate], rows[card], "ALPHA")
model.select(s, rows[card])
model.select(s, rows[plate], toggle=True)
model.select(s, rows[parent], toggle=True)
assert [r.name for r in model.picked(s)] == [card, plate, parent]
original = p.render(24)
count = len(s.objects)
size = len(bpy.data.objects)
assert layer_clip.copy(s) == 3
assert len(s.objects) == count
assert not any(o.get(layer_clip.TAG) for o in s.objects)
fx.label = "更改原效果"
ids = layer_clip.paste(s)
a, b, c = ids
assert [r.name for r in rows][:3] == ids
assert rows[b].title == "手掌 · 左" and rows[b].matte_id == a
assert not rows[b].scale_linked and rows[a].scale_linked
assert rows[b].obj.parent == rows[c].obj
assert (
    rows[a].obj.active_material.node_tree.nodes["BA.Image"].image
    == rows[card].obj.active_material.node_tree.nodes["BA.Image"].image
)
fx2 = materials.effects(rows[b].obj)[0]
assert fx2.label == "自定内容" and references.uid(fx2, 0) == a and references.mode(fx2, 0) == 3
assert fx2.node_tree != fx.node_tree
assert deform.mask_node(rows[b].obj).node_tree != deform.mask_node(rows[plate].obj).node_tree
assert deform.pin_modifier(rows[b].obj).node_group != deform.pin_modifier(rows[plate].obj).node_group
ctrl2 = animation.resolve(rows[c], "ctrl:" + id0)
ctrl2.set(0, 75)
s.frame_set(24)
assert abs(animation.resolve(rows[b], "R").values()[2] - 75) < 0.01
assert abs(animation.resolve(rows[plate], "R").values()[2] - 30) < 0.01
layer_clip.clear()
assert len(bpy.data.objects) == size + 3
assert not any(o.get(layer_clip.TAG) for o in bpy.data.objects)
assert materials.effects(rows[b].obj)[0].node_tree
for uid in ids:
    engine.delete(s, rows[uid])
model.select_ids(s, [card, plate, parent])
assert layer_clip.copy(s, cut=True) == 3
assert not any(uid in rows for uid in (card, plate, parent))
clip_store.before_save()
assert layer_clip.clipboard.archive.data
assert not any(o.get(layer_clip.TAG) for o in bpy.data.objects)
a, b, c = layer_clip.paste(s)
copy = p.render(24)
print("CUT PIXELS", np.abs(original - copy).mean(), original[..., 3].max(), flush=True)
assert original[..., 3].max() > 0.9 and np.abs(original - copy).mean() < 0.005
assert rows[b].obj.parent == rows[c].obj and rows[b].matte_id == a
second = engine.new_scene("目标", width=96, height=64, fps=60, duration=600)
target = second.bae.layers
x, y, z = layer_clip.paste(second, at=40)
assert all(target[uid].first == 40 for uid in (x, y, z))
assert (target[y].end, target[y].origin, target[y].stretch) == (232, 28, 200)
assert animation.resolve(target[y], pin).times() == [40, 100]
assert target[y].obj.parent == target[z].obj and target[y].matte_id == x
assert markers.marks(target[y])[0]["time"] == 64 and markers.marks(target[y])[0]["duration"] == 24
assert bpy.context.scene == s
print("CROSS", flush=True)
model.select(s, rows[b])
layer_clip.copy(s)
alone = layer_clip.paste(second)[0]
assert not target[alone].obj.parent and not target[alone].matte_id
assert references.uid(materials.effects(target[alone].obj)[0], 0) == references.LOCAL
assert not animation.resolve(target[alone], "R").drivers()
same = layer_clip.paste(s)[0]
assert rows[same].obj.parent == rows[c].obj and rows[same].matte_id == a
assert animation.resolve(rows[same], "R").drivers()
assert rows[same].first == 12 and rows[same].origin == 6

# A closed precomp is a shared source with independent outer effects and time.
null = engine.create(s, "NULL", "空白")
nested = compositions.nest(s, "手部")
nid = nested.name
inner = nested.source
layer_clip.copy(s)
before = len(inner.bae.layers)
try:
    layer_clip.paste(inner)
except ValueError:
    assert len(inner.bae.layers) == before
else:
    raise AssertionError("recursive composition")
other = layer_clip.paste(second, at=32)[0]
assert target[other].source == inner and target[other].first == 32
assert target[other].obj != rows[nid].obj

# An adjustment's compositor group stays alive after cutting the original.
r = engine.create(s, "ADJUST", "调色")
n = materials.add(r.obj, "INVERT")
n.label = "负片"
ch = animation.channels(r)["T"]
for t, v in [(0, 10), (30, 70)]:
    ch.set(3, v)
    ch.insert(t, 3)
layer_clip.copy(s, cut=True)
clip_store.before_save()
aid = layer_clip.paste(second, at=9)[0]
r = target[aid]
assert materials.effects(r.obj)[0].label == "负片"
assert adjustment.tree(r.obj)["bae_adjust"] == aid
assert animation.channels(r)["T"].times() == [9, 69]
assert adjustment.tree(r.obj).animation_data.drivers[0].driver.variables[0].targets[0].id == r.obj

with wave.open(str(WORK / "clip.wav"), "wb") as f:
    f.setparams((1, 2, 48000, 0, "NONE", ""))
    f.writeframes((np.sin(np.arange(48000) * 0.05) * 15000).astype("<i2").tobytes())
r = engine.load(s, WORK / "clip.wav", first=10)
base = engine.sound_strip(s, r).sound
r.audio_switch = 0
layer_clip.copy(s, cut=True)
clip_store.before_save()
snd = target[layer_clip.paste(second, at=35)[0]]
new = engine.sound_strip(second, snd)
assert new.sound == base and new.left_handle == 35 and new.right_handle == 95
assert snd.audio_switch == 0 and snd.media_length == 60
print("AUDIO", flush=True)
model.select_ids(s, [a, b, c])
assert commands._run(bpy.context, ("duplicate",)) == commands.OK
newids = {r.label or r.obj.name: r for r in model.selection(s)}
copy = newids["手掌 · 左"]
assert rows[copy.matte_id].selected and copy.obj.parent in {r.obj for r in newids.values()}
fx_clip.copy(s, rows[b], [materials.effects(rows[b].obj)[0]])
assert not layer_clip.clipboard
model.select(s, rows[b])
layer_clip.copy(s)
assert not fx_clip.clipboard
bpy.ops.wm.save_as_mainfile(filepath=str(WORK / "clip.blend"), copy=True, check_existing=False)
assert not any(obj.get(layer_clip.TAG) for obj in bpy.data.objects)
with bpy.data.libraries.load(str(WORK / "clip.blend")) as (src, _):
    assert not any(name.startswith(".剪贴板") for name in src.objects + src.node_groups)
for _ in range(2):
    restored = rows[layer_clip.paste(s)[0]]
    assert restored.obj.parent == rows[c].obj
    assert restored.matte_id == a
    assert animation.resolve(restored, pin).times() == [12, 42]
    assert references.uid(materials.effects(restored.obj)[0], 0) == a
    clip_store.before_save()
p.finish("layers")
