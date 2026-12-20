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
region = p.render(2, 宽度=50, 高度=50, 查看模式=1)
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
# Film references are small statistical fits. Check measured channel
# power, cross-correlation and one-pixel autocorrelation at unit scale.
p.image(0.5, 0.5, 0.5)
n = p.add("E13.00", 查看模式=3)
assert len(grain.STOCKS) == 14
for i, (name, sigma, k, corr) in enumerate(grain.STOCKS, 1):
    rgb = p.render(预设=i)[4:-4, 4:-4, :3]
    std = rgb.std((0, 1))
    xcorr = np.corrcoef(rgb.reshape(-1, 3), rowvar=False)[np.tril_indices(3, -1)]
    centered = rgb - 0.5
    spatial = (centered[:, 1:] * centered[:, :-1]).mean((0, 1)) / std**2
    target = 2 * np.array(k) / (1 + 2 * np.square(k))
    print(name, std.round(3), spatial.round(3), flush=True)
    assert np.allclose(std, sigma, atol=0.003), (name, std, sigma)
    assert np.allclose(xcorr, corr, atol=0.04), (name, xcorr, corr)
    assert np.allclose(spatial, target, atol=0.052), (name, spatial, target)
p.params(预设=1, 动画速度=0.5)
still = p.render(0)
assert np.allclose(still, p.render(1), atol=0.006)
next_frame = p.render(2)
smooth = p.render(1, 动画流畅=True)
assert abs(smooth - still).mean() > 0.012 and abs(next_frame - smooth).mean() > 0.012
assert abs(smooth[:, :, :3].std() - still[:, :, :3].std()) < 0.008
mono = p.render(0, 单色=True, 随机种子=19)
assert np.allclose(mono[:, :, 0], mono[:, :, 2], atol=0.006)
assert abs(mono - still).mean() > 0.02
tint = p.render(0, 色调量=100, 色调颜色=(1.0, 0.0, 0.0, 1.0))
assert tint[:, :, 0].std() > 0.015 and tint[:, :, 1].std() < 0.003
screen = p.render(0, 混合模式=4)
assert screen[2:-2, 2:-2, 0].min() > 0.49
p.params(单色=False, 色调量=0, 混合模式=3)
red = p.render(0, 红色强度=0)
assert red[:, :, 0].std() < 0.003 and red[:, :, 1].std() > 0.02
p.clear()
p.finish("grain")
