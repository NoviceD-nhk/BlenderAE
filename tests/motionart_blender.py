# SPDX-License-Identifier: GPL-3.0-or-later
"""Motion dock operations work on stable layer IDs and leave other rows alone."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import numpy as np
from frame_probe import FrameProbe

from blender_ae import (
    engine,
    materials,
    model,
    trim,
)
from blender_ae import motion_art as ma
from blender_ae import motion_paths as mp

p = FrameProbe("motionart", 384, 216, 6)
s = p.scene
ls = s.bae.layers
r = engine.create(s, "TEXT", text="星光 A\n雪 花")
src = r.name
r.obj.rotation_euler.z = 0.22
a = p.render(0)
ids = ma.split_text(s)
print([(ls[i].title, ls[i].obj.data.body, ls[i].obj.location[:]) for i in ids])
assert len(ids) == 5 and not ls[src].enabled
b = p.render(0)
print("TEXT", a.sum(), b.sum(), abs(a - b).mean())
assert a.sum() > 200 and abs(a - b).mean() < 0.003
for i in ids + [src]:
    engine.delete(s, ls[i])
r = mp.burst(s, count=4)
s.frame_set(7)
uid = r.name
ids = ma.split_shape(s)
print("split", len(ids))
assert len(ids) == 4 and all(len(ls[i].obj.data.vertices) == 4 for i in ids)
for i in ids + [uid]:
    engine.delete(s, ls[i])
r = p.image()
ma.warp(s)
print("warp")
assert materials.effects(r.obj)
a = p.render(2)
b = p.render(16)
assert np.mean(abs(a - b)) > 0.002
p.clear()
uid = r.name
v = ma.vignette(s)
print("vignette", v.kind)
assert v.kind == "SOLID"
ls[uid].enabled = False
engine.refresh(s)
a = p.render(4)
print("暗角", a[5, 5, 3], a[108, 192, 3])
assert a[:16, :16, 3].mean() > 0.45 and a[96:119, 181:202, 3].mean() < 0.05
ls[uid].enabled = True
engine.delete(s, v)
a = engine.create(s, "RECT")
tex = a.name
model.select_ids(s, [uid, tex])
ma.texture(s)
assert ls[tex].matte_id == uid and ls[uid].enabled and ls[tex].obj.parent == ls[uid].obj
assert ls[tex].blend == "MULTIPLY" and abs(ls[tex].obj.color[3] - 0.65) < 0.001
trim.apply(s, ls[tex], "P04.14")
p.finish("motionart")
