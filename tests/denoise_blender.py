# SPDX-License-Identifier: GPL-3.0-or-later
"""Noise estimation, channel fidelity, preview, blending masks and source clocks."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from frame_probe import FrameProbe

from blender_ae import compositions, engine, grain_samples, materials, references
from blender_ae.timing import Span

p = FrameProbe("denoise", 240, 120, 2)
s = p.scene
target = np.where(p.x < 0.5, 0.23, 0.72)
rng = np.random.default_rng(423)
noise = (0.025, 0.06, 0.048)
data = [target + rng.normal(0, sd, target.shape) for sd in noise]
p.image(*data)
src = p.render()
n = p.add("E13.10")
print("sigma", n.node_tree.nodes[grain_samples.SIGMA].outputs[0].default_value[:], flush=True)
assert np.allclose(n.node_tree.nodes[grain_samples.SIGMA].outputs[0].default_value[:3], noise, atol=0.004)
assert len(list(materials.controls(p.row.obj))) == 48


def visible():
    return {ch.label for _, ch in materials.fx_controls(n, shown=True)}


assert "样本 1" not in visible() and "色度抑制" in visible() and "运动敏感度" not in visible()


def close(a, b, tol=0.009):
    assert np.allclose(a, b, atol=tol), np.max(abs(a - b))


def read(**params):
    return p.render(**params)


left = np.s_[24:104, 38:94, :3]
right = np.s_[24:104, 158:204, :3]
view = read(宽度=80, 高度=50, 方框颜色=(1.0, 0.0, 1.0, 1.0))
close(view[10:25, 5:230], src[10:25, 5:230])
assert abs(view[44:71, 95:150] - src[44:71, 95:150]).mean() > 0.007
out = read(查看模式=4)
print("filtered", src[left].std((0, 1)), out[left].std((0, 1)), flush=True)
assert (out[left].std((0, 1)) < 0.65 * src[left].std((0, 1))).all()
close(out[left].mean((0, 1)), 0.23, 0.006)
close(out[right].mean((0, 1)), 0.72, 0.006)
assert out[20:90, 120, 1].mean() - out[20:90, 119, 1].mean() > 0.34
close(read(纹理=1), src)
mono = read(纹理=0.1, 模式=2, 绿色杂色深度减低=0)
close(mono[..., 1], src[..., 1])
assert "色度抑制" not in visible()
assert mono[left][..., 2].std() < src[left][..., 2].std() * 0.65
off = read(模式=1, 绿色杂色深度减低=1, 杂色深度减低=0)
close(off, src)
match = read(杂色深度减低=1, 查看模式=3, 匹配颜色=(0.23, 0.23, 0.23, 1), 匹配容差=0.16, 匹配柔和度=0.02)
assert match[left].mean() > 0.98 and match[right].max() < 0.01
close(match[:, :, :2], match[:, :, 1:3])
protected = read(查看模式=4, 与原始图像混合=100)
assert abs(protected[left] - src[left]).mean() < 0.001
assert abs(protected[right] - out[right]).mean() < 0.001
inverse = read(反转匹配=True)
assert abs(inverse[left] - out[left]).mean() < 0.001
assert abs(inverse[right] - src[right]).mean() < 0.001
assert "样本 1" not in visible()
# p.image replaces the original object below. Keep values, not a freed ID array.
extent = tuple(p.row.obj["bae_size"])
sample = read(
    查看模式=2,
    样本选择=2,
    样本数量=1,
    样本大小=20,
    采样框颜色=(0, 1, 0, 1),
    **{"样本 1": (-extent[0] * 0.25, 0, 0)},
)
assert "样本 1" in visible() and "样本 2" not in visible()
print("sample", sample[58:62, 68:73, 1].max(), flush=True)
assert sample[58:62, 68:73, 1].max() > 0.5
close(sample[right], src[right])
read(样本选择=1, 样本数量=8, 样本大小=24)
assert abs(n.inputs["样本 1"].default_value[0] + extent[0] * 0.25) < 0.00001
# The source option samples a layer before its transform opacity. Put .25
# in the actual image alpha, not the transform of an opaque solid.
original = p.uid
p.row = None
r = p.image(0.0, 0.0, 0.0, 0.25)
p.uid = original
p.fx = n
uid = r.name
r.enabled = False
engine.refresh(s)
references.choose(s, p.row.obj, n, 0, uid)
test = read(查看模式=3, 反转匹配=False, 蒙版模式=2)
close(test[left].mean(), 0.25, 0.02)
close(test[right].mean(), 0)
union = read(结合匹配和蒙版使用=2)
close(union[left].mean(), 1, 0.02)
close(union[right].mean(), 0.25, 0.02)
close(read(匹配颜色使用=1, 蒙版模式=4)[left].mean(), 0.75, 0.02)
engine.delete(s, s.bae.layers[uid])
close(read(匹配颜色使用=3)[right].mean(), 0)
p.clear()
# The sampling model must follow the keyed point in the same frame.
patch = rng.normal(0, 1, p.x.shape) * np.where(p.x < 0.5, 0.012, 0.087) + 0.5
p.image(patch, patch, patch)
n = p.add("E13.10", 查看模式=4, 样本选择=2, 样本数量=1, 样本大小=38)
location = next(ch for _, ch in materials.fx_controls(n) if ch.label == "样本 1")
for frame, val in [(0, -0.25), (10, 0.25)]:
    location.set(0, extent[0] * val)
    location.set(1, 0.0)
    location.insert(frame)
for frame, expected in [(10, 0.087), (0, 0.012), (10, 0.087)]:
    s.frame_set(frame)
    measured = n.node_tree.nodes[grain_samples.SIGMA].outputs[0].default_value[1]
    print("tracked sigma", frame, measured, flush=True)
    assert abs(measured - expected) < 0.012
p.clear()
engine.delete(s, p.row)
r = engine.create(s, "SOLID", "视频", size=(8.0, 4.0), duration=20, color=(0.4, 0.3, 0.2, 1))
for f, red in [(0, 0.39), (1, 0.39), (2, 0.455), (3, 0.39), (4, 0.39), (5, 0.93), (6, 0.93)]:
    r.obj.color[0] = red
    r.obj.keyframe_insert("color", index=0, frame=f)
s.frame_set(0)
p.row = compositions.nest(s, "运动敏感度")
engine.change_span(s, p.row, Span.read(p.row).retime(200))
n = p.add("E13.10", 查看模式=4, 杂色深度减低=0)
raw = p.render(4)[60, 120, 0]
smooth = p.render(4, 启用=True)[60, 120, 0]
moving = p.render(8)[60, 120, 0]
print("temporal", raw, smooth, moving, flush=True)
assert smooth < raw - 0.03
close(moving, 0.39, 0.021)
close(p.render(4, 时间滤波数量=0)[60, 120, 0], raw)
close(p.render(4, 时间滤波数量=100, 运动敏感度=0)[60, 120, 0], raw)
p.finish("denoise")
