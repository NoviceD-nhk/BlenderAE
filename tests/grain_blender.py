"""Validate matched grain power, source-time rules, transparency and existing noise."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import engine, grain, references
from blender_ae.timing import Span

p = FrameProbe("grain", 160, 112, 1)
s = p.scene
rng = np.random.default_rng(308)
signal = rng.normal(0.5, 0.07, p.x.shape)
donor = signal.copy()
im = np.ones((*donor.shape, 4), np.float32)
im[..., :3] = donor[..., None]
level, corr = grain.estimate(im)
assert np.allclose(level, 0.07, atol=0.009) and corr > 0.99
im[..., :3] = p.x[..., None]
assert max(grain.estimate(im)[0]) < 1e-5
im[..., 3] = 0
assert max(grain.estimate(im)[0]) == 0
src = p.image(donor, donor, donor)
source_id = src.name
src.enabled = False
engine.refresh(s)
p.row = None
p.image(0.5, 0.5, 0.5)
n = p.add("E13.03")
base = p.render()
assert base[..., 1].std() < 0.003
references.choose(s, p.row.obj, n, 0, source_id)
frame = p.render()
print("input vs render", level, frame[..., :3].std(), frame[..., :3].mean(), flush=True)
assert 0.044 < frame[..., :3].std() < 0.085
assert abs(frame[..., 0] - frame[..., 1]).mean() < 0.008
assert abs(p.render(2) - frame).mean() > 0.024
static = p.render(2, 动画速度=0)
assert abs(static - frame).mean() < 0.005
region = p.render(2, 预览大小=30, 查看模式=3)
assert region[:20, :, 1].std() < 0.003 and region[44:67, 69:92, 1].std() > 0.04
p.params(查看模式=5)
row = s.bae.layers[source_id]
engine.change_span(s, row, Span.read(row).shift(2))
assert p.render(3)[..., 1].std() < 0.003
engine.change_span(s, row, Span.read(row).shift(-2))
assert p.render(3)[..., 1].std() > 0.04
p.clear()
p.image(signal, signal, signal)
before = p.render()
n = p.add("E13.03")
references.choose(s, p.row.obj, n, 0, source_id)
assert np.abs(p.render() - before).mean() < 0.003
assert np.abs(p.render(补偿现有杂色=0) - before).mean() > 0.02
engine.delete(s, s.bae.layers[source_id])
assert references.uid(n, 0) == references.NONE
assert np.abs(p.render() - before).mean() < 0.003
p.clear()
p.finish("grain")
