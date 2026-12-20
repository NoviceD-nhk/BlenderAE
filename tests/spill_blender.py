# SPDX-License-Identifier: GPL-3.0-or-later
"""Read back the preset's RGB, alpha, linked key and neighboring frames."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import catalog, compositions, engine, materials, spill

p = FrameProbe("spill", 120, 64, 2)
s = p.scene
green = (0.0, 1.0, 0.0, 1.0)
blue = (0.0, 0.0, 1.0, 1.0)
samples = np.array(
    [green[:3], (0.12, 0.64, 0.26), (0.2, 0.28, 0.67), (0.75, 0.44, 0.1), blue[:3], (0.6, 0.6, 0.6)]
)
p.image(*samples.repeat(20, axis=0).T)


def close(actual, expected, eps=0.021):
    assert np.allclose(actual, expected, atol=eps), (actual, expected)


def tile(t=0, **values):
    return p.render(t, **values)[32, 10::20]


def labels(n):
    return [x.label for tag, x in materials.fx_controls(n, shown=True)]


n = p.add("P07.09")
stack = materials.effects(p.row.obj)
key, clean, last = stack
assert n == last and n.mute and key.inputs["视图"].default_value == 10
assert [x["kind"] for x in stack] == ["KEYLIGHT", "KEY_CLEAN", "SPILL"]
assert labels(clean) == ["其他边缘半径", "减少震颤", "Alpha 对比度", "强度"]
assert n.inputs[spill.SCREEN].links[0].from_node == key and n.inputs[spill.LINK].default_value
assert labels(n) == ["方法", "抑制"]
close(tile()[:, :3], samples)

ch = next(x for tag, x in materials.fx_controls(key) if x.label == "屏幕颜色")
for f, c in [(0, green), (12, blue)]:
    for j in range(3):
        ch.set(j, c[j])
    ch.insert(f)
on = tile()
print("key", on.round(3).tolist(), flush=True)
close(on[0, 3], 0)
close(on[1:, :3], samples[1:])
close(on[1, 3], 0.55)
close(on[2:, 3], 1.0)
materials.change(p.row.obj, n["bae_fx"], "toggle")
result = tile()
print("standard", result.round(3).tolist(), flush=True)
assert result[1, 1] < 0.28
close(result[2:, :3], samples[2:])
close(result[:, 3], on[:, 3])
close(tile(0, 抑制=0), on)
b = tile(12, 抑制=100, 方法=2)
print("blue", b.round(3).tolist(), flush=True)
assert b[2, 2] < 0.4 and b[4, 3] < 0.01
close(b[1, :3], samples[1])
assert "抠像颜色" not in labels(n) and spill.LINK in labels(n)
manual = tile(12, 关联屏幕颜色=False, 抠像颜色=green)
assert "抠像颜色" in labels(n)
assert manual[1, 1] < 0.3
close(manual[2, :3], samples[2])
close(manual[:, 3], b[:, 3])
materials.rewire(p.row.obj, [n, key, clean])
assert not n.inputs[spill.SCREEN].is_linked and spill.LINK not in labels(n)
materials.rewire(p.row.obj, stack)
assert n.inputs[spill.SCREEN].links[0].from_node == key
p.clear()

for adj in (False, True):
    r = engine.create(s, "ADJUST") if adj else p.row
    d = p.fx = catalog.apply(s, r, "E11.00")
    print("separate", adj, flush=True)
    assert not materials.edited(d)
    alone = tile()
    assert alone[1, 1] < 0.28 and alone[2, 2] < 0.32
    close(alone[3, :3], samples[3])
    close(alone[:, 3], 1.0)
    close(tile(方法=2, 溢出颜色校正=0, 降低饱和度=0)[:, :3], samples)
    if adj:
        engine.delete(s, r)
    else:
        p.clear()
alpha = np.where(p.x < 0.5, 0.25, 0.78)
p.image(alpha * 0.15, alpha * 0.3, alpha * 0.55, alpha)
for adj in (False, True):
    r = engine.create(s, "ADJUST") if adj else p.row
    c = p.fx = catalog.apply(s, r, "E11.07")
    assert not materials.edited(c)
    assert len(labels(c)) == 4
    base = p.render(强度=0)
    soft = p.render(强度=100)
    assert abs(soft[32, 59, 3] - base[32, 59, 3]) > 0.025
    close(soft[32, [12, 99], 3], [0.25, 0.78])
    close(p.render(其他边缘半径=0), base)
    close(p.render(**{"Alpha 对比度": 100})[32, [12, 99], 3], [0.0, 1.0])
    if adj:
        engine.delete(s, r)
    else:
        p.clear()
engine.delete(s, p.row)
r = engine.create(s, "SOLID", "抖动", size=(8, 4), duration=20, color=(0.4, 0.3, 0.1, 1))
for f, a in [(0, 0.7), (1, 0.7), (2, 0.22), (3, 0.7), (4, 0.7)]:
    r.obj.color[3] = a
    r.obj.keyframe_insert("color", index=3, frame=f)
s.frame_set(0)
p.row = compositions.nest(s, "含一帧透明度波动")
n = p.add("E11.07")
a = p.render(2)[32, 60]
b = p.render(2, 减少震颤=True)[32, 60]
print("chatter", a, b, flush=True)
close(a[3], 0.22)
close(b[3], 0.70)
close(b[:3], a[:3])
p.finish("spill")
