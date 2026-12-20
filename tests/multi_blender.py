# SPDX-License-Identifier: GPL-3.0-or-later
"""Application scopes, AE paste/replace, table reuse, and removing effects."""

import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import WORK, FrameProbe

from blender_ae import (
    animation,
    canvas,
    catalog,
    commands,
    engine,
    fx_apply,
    fx_stack,
    materials,
    model,
)

p = FrameProbe("batch", 96, 64, 2)
s = p.scene
C = bpy.context
from blender_ae import audiofx, expressions, fx_clip, layerfx, references

v = s.bae
layers = v.layers


def kinds(uid):
    return [n["kind"] for n in materials.effects(layers[uid].obj)]


a = engine.create(s, "SOLID", "一").name
b = engine.create(s, "SOLID", "二").name
c = engine.create(s, "CAMERA", "摄像机").name


def run(*cmd):
    assert "FINISHED" in commands._run(C, cmd), cmd
    print(cmd, model.active(s).title, canvas.status, flush=True)


model.select_ids(s, [a, b, c], focus=c)
run("add", ("E04.06", "E06.20"))
assert v.focus == a
assert kinds(a) == kinds(b) == ["CHANNEL_INVERT", "EXPOSURE"]
run("repeat", "E")
assert len(kinds(a)) == 3
assert len(fx_stack.nodes(s, layers[a])) == 1
run("add", "E07.16")
assert len(list(layerfx.corners(layers[a].obj))) == 1
keep = materials.add(layers[a].obj, "ARRAY").name
motion = animation.channels(layers[a])["P"]
motion.insert(33)

run("add", "E08.07")
run("add", "E01.09")
run("remove_effects")
assert not kinds(a) and not kinds(b)
assert not list(layerfx.corners(layers[a].obj))
assert keep in layers[a].obj.modifiers and motion.times() == [33]
assert not audiofx.stack(layers[a].obj) and not expressions.stack(layers[a].obj)
assert not canvas.key_selection
model.select(s, None)
assert not fx_apply.apply(C, ("E06.20",))
for code in ["P03.00", "P00.00", "P13.00", "P16.01", "P09.02", "P04.14", "P08.16"]:
    model.select(s, None)
    run("add", code)
    cur = model.active(s)
    print("NEW", code, cur.kind, cur.sound, flush=True)
    run("repeat", "P")

# Tables selected once apply to independent instances.
amp = WORK / "multi_table.amp"
amp.write_bytes(bytes(range(255, -1, -1)))
model.select_ids(s, [a, b])
assert bpy.ops.bae.color_table(filepath=str(amp), uid=a, kind="AMP", targets=a + "|" + b) == {"FINISHED"}
assert kinds(a) == kinds(b) == ["AMP"]
f = materials.effects(layers[a].obj)[0]
g = materials.effects(layers[b].obj)[0]
fx_clip.reset(f, layers[a].obj)
assert not f.get("bae_filename") and g.get("bae_filename")
run("remove_effects")
f = catalog.apply(s, layers[a], "E04.01")
references.choose(s, layers[a].obj, f, 0, b, 1)
assert references.uid(f, 0) == b
fx_clip.reset(f, layers[a].obj)
assert references.uid(f, 0) == references.fallback(f, 0)
run("remove_effects")
a1 = catalog.apply(s, layers[a], "E06.20")
a1.label = "新名称"
a1.inputs["曝光度"].default_value = 2.0
fx_clip.copy(s, layers[a], [a1])
b1 = catalog.apply(s, layers[b], "E06.20")
b2 = catalog.apply(s, layers[b], "E04.06")
b1.inputs["曝光度"].default_value = 1.0
fx_clip.insert(s, [layers[b]], fx_clip.clipboard)
assert kinds(b) == ["EXPOSURE", "CHANNEL_INVERT"]
old, tail = materials.effects(layers[b].obj)
assert tail == b2 and old.label == "新名称" and old.inputs["曝光度"].default_value == 2.0
catalog.apply(s, layers[b], "E06.20")
fx_clip.insert(s, [layers[b]], fx_clip.clipboard)
assert kinds(b) == ["EXPOSURE", "CHANNEL_INVERT", "EXPOSURE", "EXPOSURE"]
fx_clip.clear()
# Pasting distinct custom effects never replaces unrelated user nodes.
fx_clip.copy(s, layers[a], [materials.add(layers[a].obj, "CUSTOM")])
materials.add(layers[b].obj, "CUSTOM")
fx_clip.insert(s, [layers[b]], fx_clip.clipboard)
assert kinds(b)[-2:] == ["CUSTOM", "CUSTOM"]
fx_clip.clear()
s.frame_set(0)
p.finish("multi")
