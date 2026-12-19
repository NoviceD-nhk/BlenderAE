"""Verify visible arc length, offsets, reversal, shape styles and duplicate ownership."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import catalog, engine, materials
from blender_ae.timing import Span

p = FrameProbe("trim", 192, 128, 4)
s = p.scene
s.render.fps = 20
r = p.row = engine.create(s, "RECT", color=(1, 0.18, 0.01, 1), size=(5, 3), first=10, duration=70)
mod = catalog.apply(s, r, "P04.14")
controls = {c.label: c for _, c in materials.mod_controls(mod)}
assert len(controls) == 6, controls
assert catalog.apply(s, r, "P04.15") == mod


def frame(f):
    a = p.render(f)
    return a[..., 3]


a, b, c, d, e = map(frame, (10, 20, 38, 70, 79))
print("areas", [x.sum() for x in (a, b, c, d, e)], flush=True)
assert c.sum() > 100 and a.sum() < c.sum() * 0.05 and e.sum() < c.sum() * 0.1
assert abs(b.sum() / c.sum() - 0.5) < 0.08 and np.abs(b - d).mean() < 0.008
controls["入场反向"].set(0, 1)
reverse = frame(20)
assert np.abs(reverse - b).sum() > 0.8 * c.sum()
controls["绘制方式"].set(0, 2)
filled = frame(36)
assert filled.sum() > c.sum() * 4
engine.change_span(s, r, Span.read(r).trim("in", 25))
assert frame(25).sum() < 5
controls["入场时长"].set(0, 0.25)
assert frame(32).sum() > 0.94 * filled.sum()
clone = engine.duplicate(s, p.row)
mat = next(
    m.node_group.nodes.get("BA.TrimMaterial")
    for m in clone.obj.modifiers
    if m.node_group.get("bae_layerfx") == "TRIM_PATHS"
)
assert mat.inputs["Material"].default_value == clone.obj.active_material
engine.delete(s, clone)
p.finish("trim")
