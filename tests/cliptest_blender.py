# SPDX-License-Identifier: GPL-3.0-or-later
"""Effects, including edited graphs, are independent after duplication and pasting."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import bpy
import numpy as np
from frame_probe import FrameProbe

from blender_ae import (
    engine,
    fx_clip,
    fx_mix,
    materials,
    node_controls,
    paths,
)

p = FrameProbe("cliptest", 96, 64, 2)
s = p.scene
r = p.image(0.2, 0.46, 0.9)
f = p.add("E04.06")


def channel(n, label):
    return next(ch for _, ch in materials.fx_controls(n) if ch.label == label)


c = channel(f, "与原始图像混合")
for t, v in [(10, 0), (30, 100)]:
    c.set(0, v)
    c.insert(t)


def pix(t=10):
    v = p.render(t)[32, 48]
    print("PIX", t, v, flush=True)
    return v[0]


def duplicate(nodes):
    ids = fx_clip.insert(s, [r], [fx_clip.Record.capture(s, r, n, False) for n in nodes], duplicate=True)[
        r.name
    ]
    return [n for n in materials.effects(r.obj) if n["bae_fx"] in ids]


assert abs(pix() - 0.8) < 0.01
g = duplicate([f])[0]
assert not materials.edited(g) and g.node_tree != f.node_tree
assert channel(g, "与原始图像混合").times() == [10.0, 30.0]
assert abs(pix() - 0.2) < 0.01
fx_clip.reset(g)
assert not channel(g, "与原始图像混合").fcurves()
assert abs(pix(30) - 0.8) < 0.01
assert channel(f, "与原始图像混合").times() == [10, 30]
fx_clip.copy(s, r, [f])
f.inputs["通道"].default_value = 3
p.clear()
assert abs(pix() - 0.2) < 0.01
s.frame_set(42)
fx_clip.insert(s, [r], fx_clip.clipboard)
fx_clip.clear()
n = materials.effects(r.obj)[0]
assert n.inputs["通道"].default_value == 1
assert channel(n, "与原始图像混合").times() == [42.0, 62.0]
assert abs(pix(42) - 0.8) < 0.01
assert abs(pix(52) - 0.5) < 0.01
assert abs(pix(62) - 0.2) < 0.01
m = paths.append(r, [(-5, -2), (0, -2), (0, 2), (-5, 2)])
fx_mix.set_masks(r.obj, n, [0])
g = duplicate([n])[0]
assert fx_mix.refs(g) == (0,) and not materials.edited(g)
assert np.allclose(p.render(42)[32, [29, 77], 0], 0.2, atol=0.01)
f = p.add("E02.11", 模糊度=2)
fx_clip.copy(s, r, [n, f])
from blender_ae import clip_store

clip_store.before_save()
assert not any(t.get(fx_clip.TAG) for t in bpy.data.node_groups)
dst = engine.create(s, "SOLID", color=(0.2, 0.23, 0.26, 1))
s.frame_set(60)
fx_clip.insert(s, [dst], fx_clip.clipboard)
a, b = materials.effects(dst.obj)
assert channel(a, "与原始图像混合").times() == [60.0, 80.0]
assert not fx_mix.refs(a)
assert b.inputs["模糊度"].default_value == 2
assert abs(pix(60) - 0.8) < 0.02
fx_clip.clear()
engine.delete(s, dst)
r = p.row
p.clear()
paths.remove(r)
custom = materials.add(r.obj, "CUSTOM")
node_controls.entering(custom.node_tree)
src, out = (
    next(n for n in custom.node_tree.nodes if n.type == "GROUP_INPUT"),
    next(n for n in custom.node_tree.nodes if n.type == "GROUP_OUTPUT"),
)
node = custom.node_tree.nodes.new("ShaderNodeGamma")
node.inputs[1].default_value = 2.0
custom.node_tree.links.new(src.outputs[0], node.inputs[0])
custom.node_tree.links.new(node.outputs[0], out.inputs[0])
node_controls.leaving(custom.node_tree)
assert materials.edited(custom)
fx_clip.copy(s, r, [custom])
clip_store.before_save()
node.inputs[1].default_value = 0.3
p.clear()
fx_clip.insert(s, [r], fx_clip.clipboard)
assert abs(pix() - 0.04) < 0.02
assert materials.edited(materials.effects(r.obj)[0])
fx_clip.clear()
assert not any(t.get(fx_clip.TAG) for t in bpy.data.node_groups)
p.clear()
from blender_ae import fx_stack

f = p.add("E04.06")
g = p.add("E06.20", 曝光度=-1)
assert abs(pix() - 0.4) < 0.02
fx_stack.move(r.obj, [g], f["bae_fx"])
assert abs(pix() - 0.9) < 0.02
p.finish("cliptest")
