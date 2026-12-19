"""Anchor attachment, controller restoration, repeatable colour variants and waveforms."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import animation, catalog, engine, force_anchor
from blender_ae import expressions as ex

p = FrameProbe("behavior", 144, 80, 3)
s = p.scene
p.row = engine.create(s, "SOLID", size=(4, 2), color=(1, 0.25, 0.05, 1))


def pivot(row):
    return animation.channels(row)["A"]


ctrl = pivot(p.row)
ctrl.set(0, -0.6)
ctrl.set(1, 0.25)
ctrl.insert(0)
ctrl.set(0, 0.5)
ctrl.insert(20)
s.frame_set(10)
old = ctrl.values()
item = catalog.apply(s, p.row, "P04.08")
tag = "ctrl:" + item["id"]
menu = animation.resolve(p.row, tag)
print("menu", menu.label, menu.choices, flush=True)
for i, pos in enumerate(((0, 0), (-2, 0), (2, 0), (0, 1), (-2, 1), (2, 1), (0, -1), (-2, -1), (2, -1)), 1):
    menu.set(0, i)
    s.frame_set(10)
    print(
        i,
        ctrl.values(),
        [(d.driver.is_simple_expression, d.driver.is_valid) for d in ctrl.drivers()],
        flush=True,
    )
    assert np.allclose(ctrl.values()[:2], pos)
    assert all(d.driver.is_simple_expression and d.driver.is_valid for d in ctrl.drivers())
sample = animation.resolve(p.row, tag + ":sample")
assert not sample.keyable
sample.set(0, 1.5)
force_anchor.refresh(s, p.row)
other = engine.duplicate(s, p.row)
animation.resolve(other, tag).set(0, 2)
s.frame_set(10)
assert np.allclose(pivot(other).values(), [-2, 0, 0])
assert np.allclose(pivot(p.row).values(), [2, -1, 0])
engine.delete(s, other)
ex.change(s, p.row, tag, "delete")
s.frame_set(10)
assert not pivot(p.row).drivers() and np.allclose(pivot(p.row).values(), old)
assert pivot(p.row).times() == [0, 20]
p.image(0.25, 0.3, 0.2, p.disc)
n = p.add("P04.22")
a = p.render(0)
b = p.render(14)
c = p.render(0)
print("random", a[40, 72], b[40, 72], flush=True)
assert abs(a - c).mean() < 0.003 and abs(a - b).mean() > 0.01
d = p.render(17, 基色=(1, 0, 0, 1), 明度变化=0, 饱和度变化=0, 色相变化=0)
assert np.allclose(d[40, 72], [1, 0, 0, 1], atol=0.03) and d[2, 6, 3] < 0.02
p.clear()
s.render.fps = 20
s.frame_set(0)
p.clear()
from blender_ae.timing import Span

item = catalog.apply(s, p.row, "P04.25")
fields = {ch.label: ch for _, ch in ex.controls(p.row.obj, item)}
out = ex.field(p.row.obj, item)


def wave(t):
    s.frame_set(t)
    return out.values()[0]


for i, expect in enumerate(
    ([50, 100, 50, 0], [0, 50, 100, 50], [0, 25, 50, 75], [100, 75, 50, 25], [100, 100, 0, 0]), 1
):
    fields["波形"].set(0, i)
    got = [wave(t) for t in (0, 5, 10, 15)]
    print("wave", i, got, flush=True)
    assert np.allclose(got, expect, atol=0.01)
    assert all(
        f.driver.is_simple_expression and f.driver.is_valid for f in p.row.obj.animation_data.drivers
    )
engine.change_span(s, p.row, Span.read(p.row).shift(10).retime(200))
assert wave(25) > 98 and wave(32) < 1
ex.change(s, p.row, "ctrl:" + item["id"], "delete")
assert not any(x.startswith(ex.PREFIX + item["id"]) for x in p.row.obj.keys())
p.finish("behavior")
