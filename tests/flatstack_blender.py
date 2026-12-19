"""Compare masked shadows, opacity ordering and animated stroke controls across a precomp."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import animation, compositions, deform, engine, materials
from blender_ae.timing import Span

p = FrameProbe("flatstack", 160, 100, 6)
s = p.scene


def equivalent(a, b):
    error = abs(a - b).mean()
    print("mean", float(error), flush=True)
    assert error < 0.018


def nested(times):
    before = [p.render(t) for t in times]
    s.frame_set(0)
    p.row = compositions.nest(s, "测试独立画面")
    assert p.row.kind == "FLAT"
    p.fx = None
    for t, a in zip(times, before):
        equivalent(a, p.render(t))
    engine.change_span(s, p.row, Span.read(p.row).retime(200))
    for t, a in zip(times, before):
        equivalent(a, p.render(2 * t))
    return before


p.image(1, 0.25, 0.1)
p.row.obj.scale[:2] = (0.6, 0.6)
w, h = p.row.obj["bae_size"]
deform.mask(
    p.row, [(-0.45 * w, -0.35 * h), (0.45 * w, -0.35 * h), (0.45 * w, 0.35 * h), (-0.45 * w, 0.35 * h)]
)
a = p.add("E15.08", 方向=90, 不透明度=100)
ch = next(ch for _, ch in materials.fx_controls(a) if ch.label == "距离")
for t, d in [(0, 16), (20, 37)]:
    ch.set(0, d)
    ch.insert(t)
ch = animation.channels(p.row)["T"]
ch.set(0, 100)
ch.insert(0)
ch.set(0, 60)
ch.insert(20)
before = nested((0, 10, 20))
assert before[0][50, 129, 3] > 0.98 and before[0][50, 140, 3] < 0.02
assert p.render(40)[50, 140, 3] > 0.33
s.frame_set(0)
p.image()
w, h = p.row.obj["bae_size"]
deform.mask(p.row, [(-0.4 * w, 0), (0.4 * w, 0)], closed=False)
n = p.add("E09.23", 绘画样式=2, 画笔大小=6)
ch = next(ch for _, ch in materials.fx_controls(n) if ch.label == "结束")
for t, d in [(0, 5), (25, 95)]:
    ch.set(0, d)
    ch.insert(t)
before = nested((0, 14, 25))
assert p.render(50)[50, 110, 3] > 0.98 and p.render(0)[50, 110, 3] < 0.02
p.finish("flatstack")
