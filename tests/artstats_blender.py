# SPDX-License-Identifier: GPL-3.0-or-later
"""Analysing a precomposition follows its own clock and does not alter its playhead."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from frame_probe import FrameProbe

from blender_ae import (
    catalog,
    color_stats,
    compositions,
    engine,
    flat_pixels,
    fx_mix,
    grain_samples,
    materials,
    paths,
    references,
    tone_scope,
)
from blender_ae.timing import Span

p = FrameProbe("artstats", 800, 400, 2)
s = p.scene
ramp = np.select((p.x < 0.25, p.x < 0.5, p.x < 0.75), (0.1, 0.3, 0.56), 0.7)
p.image(ramp, ramp, ramp)
inv = p.add("E04.06")
mix = inv.inputs["与原始图像混合"]
for i, v in ((0, 100), (5, 0)):
    mix.default_value = v
    mix.keyframe_insert("default_value", frame=i)
s.frame_set(0)
p.row = compositions.nest(s, "色板")
assert flat_pixels.identity(p.row)
engine.change_span(s, p.row, Span.read(p.row).retime(200))
n = p.add("E06.02", 瞬时平滑=0)
time = p.row.source.frame_current
for i, expected in [(0, [0.1, 0.7]), (10, [0.3, 0.9]), (0, [0.1, 0.7])]:
    s.frame_set(i)
    values = color_stats.compute(s, p.row, n)[0, :2, 0]
    hist, label = tone_scope.histogram(p.row, n)
    print("precomp", i, values, label, flush=True)
    assert label == "预合成" and np.allclose(values, expected, atol=0.0005)
    bins = np.flatnonzero(hist[1])
    assert np.allclose(bins[[0, -1]] / 255, expected, atol=0.005)
    assert time == p.row.source.frame_current
props = {ch.label: ch for _, ch in materials.fx_controls(n)}
props["瞬时平滑"].set(0, 0)
single = []
for t in range(6):
    s.frame_set(2 * t)
    single.append(color_stats.compute(s, p.row, n)[0, :2, 0])
s.frame_set(0)
props["瞬时平滑"].set(0, 5 / s.render.fps)
p.params(场景检测=False)
v = color_stats.compute(s, p.row, n)[0, :2, 0]
print("temporal", v, flush=True)
assert abs(v[0] - 0.1) > 0.03 and np.allclose(v, np.mean(single, axis=0), atol=0.001)
p.clear()

w, h = p.row.obj["bae_size"]
paths.append(p.row, [(-w / 2, -h / 2), (0, -h / 2), (0, h / 2), (-w / 2, h / 2)])
flip = p.add("E04.06")
fx_mix.set_masks(p.row.obj, flip, [0])
n = p.add("E06.15")
out = p.render(0, 示例=1)
expected = (0.9 + 0.7 + 0.56 + 0.7) / 4
print("masked", out[200, 400], expected, flush=True)
assert n.node_tree.get("bae_data_key") != "spatial"
hist, label = tone_scope.histogram(p.row, n)
assert label == "效果输入" and abs(np.average(np.arange(256), weights=hist[0]) / 255 - expected) < 0.003
assert hist[3, 255] == hist[3].sum()
assert abs(out[200, 400, 0] - expected) < 0.004
p.clear()

rng = np.random.default_rng(51)
noise = rng.normal(0, 1, p.x.shape) * np.where(p.x < 0.5, 0.015, 0.087) + 0.5
p.image(noise, noise, noise)
p.row = compositions.nest(s, "颗粒")
art = grain_samples.source(s, p.row, 0)
raw = flat_pixels.picture(art.scene, 0, (p.w, p.h))
auto = art.measure(6, 64, None)
assert len(auto.centers) == 6
same = grain_samples.measure(raw, 6, 64, auto.centers)
print("one-to-one", auto.sigma, same.sigma, flush=True)
assert np.allclose(auto.sigma, same.sigma, atol=0.00001)
n = p.add("E13.10", 样本选择=2, 样本数量=1, 样本大小=80)
for u, level in [(0.25, 0.015), (0.75, 0.087)]:
    n.inputs["样本 1"].default_value = ((u - 0.5) * w, 0, 0)
    s.frame_set(0)
    sample = n.node_tree.nodes[grain_samples.SIGMA].outputs[0].default_value[1]
    print("denoise", u, sample, flush=True)
    assert abs(sample - level) < 0.005
p.clear()
source = p.row.name
p.row.enabled = False
engine.refresh(s)
p.row = None
p.image(0.5, 0.5, 0.5)
before = [e.name for e in s.compositor_effects]
n = p.fx = catalog.apply(s, p.row, "E13.03")
p.params(样本选择=2, 样本数量=1, 样本大小=80)
print("stack", before, [e.name for e in s.compositor_effects], flush=True)
assert before == [e.name for e in s.compositor_effects]
assert n in materials.effects(p.row.obj)
assert any(source in v.targets for key, v in references.controls(p.row.obj, n) if v.label == "杂色源图层")
references.choose(s, p.row.obj, n, 0, source)
n.inputs["样本 1"].default_value = (w * 0.25, 0, 0)
out = p.render(查看模式=5)
print("match grain", out[..., 1].std(), flush=True)
assert 0.06 < out[..., 1].std() < 0.12
p.finish("artstats")
