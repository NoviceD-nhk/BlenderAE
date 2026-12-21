# SPDX-License-Identifier: GPL-3.0-or-later
"""Bound shader expansion and test animated, editable stacked filters in Blender."""

import sys
from functools import lru_cache
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe

from blender_ae import engine, materials, project, sampling


def check(obj):
    """Count group *instances* before allowing the GPU to compile the graph."""
    seen = set()

    @lru_cache(None)
    def expanded(tree):
        seen.add(tree)
        assert len(tree.nodes) <= 20, (tree.name, len(tree.nodes))
        assert all(link.is_valid for link in tree.links), tree.name
        return len(tree.nodes) + sum(
            expanded(n.node_tree) for n in tree.nodes if getattr(n, "node_tree", None)
        )

    root = materials.tree_for(obj)
    size = expanded(root)
    assert size < 2000, size
    stack = materials.effects(obj)
    assert len(stack) == 4
    for i, fx in enumerate(stack):
        assert not materials.edited(fx), fx.label
        assert len(fx.node_tree.nodes) <= 4
        assert len(list(sampling.samplers(fx.node_tree))) == 1
        inputs = [s for s in fx.inputs if s.name.startswith(sampling.INPUT)]
        assert len(inputs) == int(i > 0)
        if i:
            assert inputs[0].type == "BUNDLE"
            assert inputs[0].links[0].from_node == stack[i - 1]
    print("STACK", len(root.nodes), "expanded", size, "graphs", len(seen), flush=True)
    return {t for t in seen if t.get("bae_iteration") or t.get("bae_sampler") or t.get("bae_filter")}


p = FrameProbe("stackperf", 96, 64, 1)
alpha = (0.6 + 0.4 * p.y) * p.disc
row = p.image(p.x * alpha, p.checks * alpha, (1 - p.y) * alpha, alpha)
s, obj = p.scene, row.obj
initial = p.render()
blur, glow, vr, shadow = [materials.add(obj, k) for k in ("BLUR", "GLOW", "VR_BLUR", "SHADOW")]
glow.inputs["发光阈值"].default_value = 23
glow.inputs["发光半径"].default_value = 7.5
vr.inputs["模糊度"].default_value = 3.25
shadow.inputs["距离"].default_value = 8
check(obj)

# Both a zero and a non-zero radius travel through exactly the same sockets.
for fx, prop, value in ((blur, "模糊度", 11), (shadow, "柔和度", 6)):
    ch = next(ch for _, ch in materials.fx_controls(fx) if ch.label == prop)
    for frame, v in ((0, 0), (10, value)):
        ch.set(0, v)
        ch.insert(frame)
    assert ch.times() == [0, 10]
zero = p.render(0)
wide = p.render(10)
assert abs(zero - initial).mean() > 0.01
assert abs(wide - zero).mean() > 0.01
assert wide[..., 3].min() < 0.4 < wide[..., 3].max()

materials.change(obj, glow["bae_fx"], "up")
check(obj)
assert abs(wide - p.render(10)).mean() > 0.0005
materials.change(obj, glow["bae_fx"], "down")
for _ in range(2):
    materials.change(obj, vr["bae_fx"], "toggle")
project.migrate()
check(obj)
assert np.allclose(p.render(10), wide, atol=1 / 255)
assert np.allclose(p.render(0), zero, atol=1 / 255)

copy = engine.duplicate(s, p.row)
assert not check(copy.obj).intersection(check(obj))
copy_glow = materials.effects(copy.obj)[1]
copy_glow.inputs["发光半径"].default_value = 2
assert glow.inputs["发光半径"].default_value == 7.5
for fx in list(materials.effects(copy.obj)):
    materials.change(copy.obj, fx["bae_fx"], "delete")
engine.delete(s, copy)

path = str(WORK / "stackperf.blend")
name = s.name
bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, compress=True)
bpy.ops.wm.open_mainfile(filepath=path, use_scripts=False)
bpy.context.window.scene = p.scene = bpy.data.scenes[name]
check(p.row.obj)
assert np.allclose(p.render(10), wide, atol=1 / 255)
p.clear()
assert not [t.name for t in bpy.data.node_groups if t.get("bae_sampler") or t.get("bae_iteration")]
p.finish("stackperf")
