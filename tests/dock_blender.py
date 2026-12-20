# SPDX-License-Identifier: GPL-3.0-or-later
"""Motion dock operations work on stable layer IDs and leave other rows alone."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import bpy
import numpy as np
from frame_probe import FrameProbe

from blender_ae import animation, canvas, engine, keys, model, project
from blender_ae import motion_layers as ml

p = FrameProbe("dock")
s = p.scene
ls = s.bae.layers
ids = []
for i in range(4):
    r = engine.create(s, "SOLID", name="牌" + str(i), first=i, duration=100)
    r.obj.location.x = i - 1
    ids.append(r.name)
bpy.context.view_layer.update()
a, b, c, d = ids
sel = [d, b, a]
model.select_ids(s, sel)
ml.reverse(s)
assert [r.name for r in ls][:4] == [a, c, b, d]
ml.rename(s, "画卡", "·", "_", serial="AFTER", start=3)
assert ls[b].title == "·画卡 04_", ls[b].title
ml.flip(s, 0)
assert ls[a].obj.scale.x == -1 and ls[c].obj.scale.x == 1
ml.stagger(s, 4)
assert [ls[k].first for k in sel] == [3, 7, 11]
for uid in ids:
    ch = animation.channels(ls[uid])["P"]
    ch.insert(15)
    ch.set(1, 0.4)
    ch.insert(21)
keys.highlight(s, {(a, "P", 15), (a, "P", 21)})
s.frame_set(34)
before = keys.clipboard
keys.paste(s, True, source=keys.snapshot(s)[0])
assert keys.clipboard is before
assert animation.channels(ls[a])["P"].times() == [15, 21, 34, 40]
assert abs(animation.channels(ls[a])["P"].fcurves(1)[0].evaluate(34) - 0.4) < 0.001
ml.grab(s)
assert len(canvas.key_selection) == 10, len(canvas.key_selection)
s.frame_set(0)
model.select_ids(s, sel)
before = {k: ls[k].obj.matrix_world.copy() for k in sel}
ml.parent(s)
bpy.context.view_layer.update()
assert ls[d].obj.parent == ls[b].obj and ls[b].obj.parent == ls[a].obj
root = ml.null(s)
bpy.context.view_layer.update()
print("null", root.obj.location, [ls[k].obj.matrix_world.translation[:] for k in sel], flush=True)
assert ls[a].obj.parent == root.obj
for k in sel:
    assert np.allclose(before[k], ls[k].obj.matrix_world, atol=1.0e-4), (
        k,
        before[k],
        ls[k].obj.matrix_world,
    )
model.select(s, ls[c])
ml.echo(s, 2, 6, 0.5)
copies = model.selection(s)
print("echo", [(r.title, r.first, r.obj.color[3]) for r in copies])
assert len(copies) == 2 and all(r.obj.get("bae_echo_source") == c for r in copies)
assert [r.first for r in copies] == [ls[c].first + 6, ls[c].first + 12]
assert [r.obj.color[3] for r in copies] == [0.5, 0.25]
ml.sort_project(s)
assert any(x.kind == "FOLDER" and x.asset.system.startswith("motion/") for x in project.items().values())
p.finish("dock")
