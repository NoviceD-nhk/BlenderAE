"""Check sample statistics, neutral grading, kernel shifts and link modes."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import WORK, FrameProbe

from blender_ae import catalog, engine, materials, references

p = FrameProbe("color", 96, 64, 2)
p.image(0.24 + p.x * 0.44, 0.25 + p.x * 0.48, 0.3 + p.x * 0.4)
s = p.scene
base = p.render()
for code in ("E06.00", "E06.01", "E06.02"):
    p.add(code)
    a = p.render()
    assert np.all(a[32, 3, :3] < 0.18) and np.all(a[32, -4, :3] > 0.82), a[32, [3, -4]]
    b = p.render(与原始图像混合=100)
    assert abs(base[4:-4, 4:-4] - b[4:-4, 4:-4]).mean() < 0.008
    p.clear()
p.add("E06.19")
a = p.render()
assert a[32, -7, 0] - a[32, 7, 0] > 0.65
assert abs(base - p.render(色调均化量=0)).mean() < 0.008
p.clear()
p.add("E06.06")
a = p.render(中间调偏色=(0.91, 0.42, 0.33, 1))
assert a[32, 48, 0] < base[32, 48, 0] - 0.09
p.clear()
p.image(0.4, 0.5, p.checks)
base = p.render()
n = p.add("E06.08")
assert abs(p.render() - base).mean() < 0.008
b = p.render(**{"2 - 第 2 行": 0, "3 - 第 2 行": 1})
assert abs(b[5:-5, 4:-5, 2] - base[5:-5, 5:-4, 2]).mean() < 0.009
assert abs(b - base).mean() > 0.013
p.clear()
src = engine.create(s, "SOLID", "样本", color=(0.23, 0.51, 0.84, 1))
src.obj.location = (20, 0, 0)
n = p.add("E06.15")
references.choose(s, p.row.obj, n, 0, src.name)
for i in (1, 2, 4, 6):
    a = p.render(示例=i)[32, 48, :3]
    assert np.allclose(a, (0.23, 0.51, 0.84), atol=0.02), a
p.clear()
n = p.add("E06.26")
fields = list(materials.fx_controls(n))
assert len(set(ch.section for _, ch in fields)) >= 6
a = p.render()
assert abs(a - base).mean() < 0.005
b = p.render(曝光度=-1)
assert np.allclose(b[32, 48, :3], a[32, 48, :3] * 0.5, atol=0.02)
warm = p.render(曝光度=0, 色温=50)
assert warm[32, 48, 0] > a[32, 48, 0] + 0.06
assert any(n.bl_idname == "ShaderNodeRGBCurve" for n in n.node_tree.nodes)
p.clear()
clip = next(WORK.glob("testmovie*.mp4"), None)
if clip:
    engine.delete(s, p.row)
    s.render.fps = 12
    p.row = engine.load(s, str(clip), 0)
    n = p.add("E06.01")
    props = {ch.label: ch for _, ch in materials.fx_controls(n)}
    from blender_ae import color_stats, fill, paintdata

    def black(t):
        s.frame_set(t)
        assert n.node_tree["bae_data_key"] != "spatial"
        return fill.source_data(paintdata.bank(n.node_tree))[0, 0, 0]

    single = [black(t) for t in range(6)]
    props["瞬时平滑"].set(0, 0.125)
    n.inputs["场景检测"].default_value = False
    assert abs(black(0) - np.mean(single[:3])) < 0.001
    assert abs(black(2) - np.mean(single[:5])) < 0.001
    assert abs(black(5) - np.mean(single[-3:])) < 0.001
    samples = {}
    for i, value in enumerate((0.16, 0.17, 0.19, 0.92, 0.95)):
        d = color_stats.Distribution("AUTO_COLOR")
        d.accept(np.array([[value] * 3 + [1.0]], np.float32))
        samples[i] = d
    assert len(list(color_stats.around(samples, 2, False))) == 5
    assert len(list(color_stats.around(samples, 2, True))) == 3
    assert p.render(3)[32, 48, 3] > 0.98
    p.clear()
from blender_ae import expressions

p.image(p.x, p.y, 0.3)
entry = catalog.apply(s, p.row, "P07.13")
ctrls = [ch for _, ch in expressions.controls(p.row.obj, entry)]
point, radius, rgba = ctrls
assert np.allclose(rgba.values(), [0.5, 0.5, 0.3, 1], atol=0.02)
point.set(0, -2.5)
point.insert(0)
point.set(0, 2.5)
point.insert(8)
radius.set(0, 3)
for t, r in ((0, 0.25), (4, 0.5), (8, 0.75)):
    s.frame_set(t)
    assert abs(rgba.values()[0] - r) < 0.02, (t, rgba.values())
fx = p.add("E09.15")
tag = next(tag for tag, ch in materials.fx_controls(fx) if ch.is_color)
expressions.connect(s, p.row, tag, None, p.row, entry["id"])
assert abs(p.render(0)[30, 40, 0] - 0.25) < 0.03
assert abs(p.render(8)[30, 40, 0] - 0.75) < 0.03
expressions.change(s, p.row, "ctrl:" + entry["id"], "delete")
assert not p.row.obj.get("bae_has_sampling")
p.finish("colorfx")
