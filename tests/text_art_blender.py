"""Animated fill and true outlines on Chinese and Latin glyphs."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import catalog, engine, materials

p = FrameProbe("text_art", 384, 180, 4)
s = p.scene
p.row = engine.create(s, "TEXT", text="图形设计 Abc\nHELLO AE", color=(0.04, 0.22, 0.76, 1))
obj = p.row.obj


def add(code):
    s.frame_set(0)
    m = catalog.apply(s, p.row, code)
    assert all(k.is_valid for k in m.node_group.links)
    return m


def remove(m):
    materials.change(p.row.obj, "m:" + m.name, "delete")


original = p.render()
m = add("P21.01")
a = p.render(0)
b = p.render(17)
c = p.render(36)
select = c[..., 3] > 0.95
print("wipe", a[select, 0].mean(), b[select, 0].mean(), c[select, 0].mean(), flush=True)
assert a[select, 0].mean() < 0.11 and c[select, 0].mean() > 0.95 and 0.19 < b[select, 0].mean() < 0.8
pulse = add("P21.08")
controls = {h.label: h for _, h in materials.mod_controls(pulse)}
controls["描边宽度"].set(0, 0.08)
controls["描边颜色"].set(1, 0)
controls["描边颜色"].set(2, 0)
start = p.render(0)
peak = p.render(4)
print("outline", start[..., 3].sum(), peak[..., 3].sum(), flush=True)
assert peak[..., 3].sum() > 1.16 * start[..., 3].sum()
assert ((peak[..., 0] > 0.8) & (peak[..., 1] < 0.05) & (peak[..., 3] > 0.3)).sum() > 500
clone = engine.duplicate(s, p.row)
assert materials.tree_for(clone.obj).nodes.get("BA.ArtSource")
engine.delete(s, clone)
remove(pulse)
assert np.abs(c - p.render(36)).mean() < 0.003
remove(m)
assert not materials.tree_for(obj).nodes.get("BA.ArtSource")
assert abs(p.render() - original).mean() < 0.002
for code in ("P21.12", "P21.13", "P23.14", "P23.08", "P15.29"):
    print("style", code, flush=True)
    m = add(code)
    a = p.render(4)
    b = p.render(11 if code == "P23.14" else 17)
    assert np.abs(b - a).mean() > 0.001
    remove(m)
for code, spec in catalog.TEXT_PRESETS.items():
    if spec.get("pattern") != "light" or code.startswith("P08"):
        continue
    m = add(code)
    assert len([x for _, x in materials.mod_controls(m) if x.label == "进度"]) == 1
    a = p.render(9)
    b = p.render(32)
    c = p.render(54)
    print("light", code, np.abs(b - a).mean(), np.abs(b - c).mean(), flush=True)
    assert max(np.abs(b - a).mean(), np.abs(b - c).mean()) > 0.00008, code
    if code == "P23.13":
        alpha = original[..., 3] > 0.99
        assert b[..., 3][alpha].std() > 0.055
        assert b[..., 2][alpha].std() > 0.1
    remove(m)
    assert not materials.tree_for(obj).nodes.get("BA.ArtSource")
for i in range(12):
    code = f"P19.{i:02d}"
    m = add(code)
    a = p.render(14)
    b = p.render(27)
    amount = np.abs(a - b).mean()
    print("graphics", code, amount, flush=True)
    assert amount > 0.00001, code
    controls = {h.label: h for _, h in materials.mod_controls(m)}
    controls["保留原文"].set(0, 1)
    c = p.render(27)
    # The source lettering keeps its original pivots, line breaks and ink.
    solid = original[..., 3] > 0.995
    assert c[solid, 3].mean() > 0.99 and abs(c[solid, :3] - original[solid, :3]).mean() < 0.012, code
    if i == 7:
        assert b[solid, 3].mean() < 0.95
        assert ((c[..., 3] > 0.2) & (original[..., 3] < 0.01)).sum() > 10
    remove(m)
p.finish("text_art")
