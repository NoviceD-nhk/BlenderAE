"""Test directional blur, alpha compositing and subsequent text selectors."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import catalog, engine, materials, text_motion

p = FrameProbe("text_blur", 416, 208, 6)
s = p.scene
p.row = engine.create(s, "TEXT", text="中", color=(0.65, 0.8, 1, 1))
obj = p.row.obj


def add(code):
    s.frame_set(0)
    return catalog.apply(s, p.row, code)


def controls(m, **values):
    for _, field in materials.mod_controls(m):
        if field.label in values:
            field.set(0, values[field.label])


def remove(m):
    materials.change(obj, "m:" + m.name, "delete")


def extent(a):
    y, x = np.where(a[..., 3] > 0.04)
    return np.array([np.ptp(x), np.ptp(y)])


raw = p.render()
m = add("P30.01")
assert obj.active_material.use_transparency_overlap
assert p.render(0)[..., 3].max() < 0.01
assert np.abs(p.render(36) - raw).mean() < 0.002
controls(m, 错开=0, 水平模糊量=95, 垂直模糊量=0, 不透明度=100)
wide = p.render(18)
controls(m, 水平模糊量=0, 垂直模糊量=95)
tall = p.render(18)
controls(m, 垂直模糊量=0)
same = p.render(18)
print("directional", extent(raw), extent(wide), extent(tall), flush=True)
assert abs(same - raw).mean() < 0.002
assert extent(wide)[0] > extent(raw)[0] + 10 and abs(extent(wide)[1] - extent(raw)[1]) <= 1
assert extent(tall)[1] > extent(raw)[1] + 10 and abs(extent(tall)[0] - extent(raw)[0]) <= 1
remove(m)
assert (
    not obj.active_material.use_transparency_overlap
    or obj.active_material.surface_render_method != "BLENDED"
)
obj.data.body = "BLUE NOTE"
m = add("P30.00")
text_motion.sync(obj)
controls(m, 水平模糊量=22, 垂直模糊量=38)
first = p.render(18)
assert first[:, :205, 3].sum() > 200 and first[:, 212:, 3].max() < 0.02
typed = add("P16.27")
mid = p.render(14)
assert mid[:, :208, 3].sum() > 90 and mid[:, 222:, 3].max() < 0.02
remove(typed)
remove(m)
for code in ("P30.02", "P30.03", "P30.04", "P30.05", "P15.06", "P15.09"):
    m = add(code)
    a = p.render(8)
    b = p.render(20)
    assert np.abs(a - b).mean() > 0.001, code
    remove(m)
p.finish("text_blur")
